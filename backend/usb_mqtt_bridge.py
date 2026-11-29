"""
PRIME-Factory — USB demo bridge (no Wi-Fi required).

The dashboard only reads MQTT.  During a demo without Wi-Fi this bridge takes
the Arduino telemetry line from a USB serial port and publishes the exact same
JSON contract the ESP firmware normally publishes over MQTT.

Two sources are supported:
  esp     — ESP32-S3 USB serial at 115200, lines prefixed with ``[T] ``
            (the ESP firmware reprints the raw Arduino line to Serial0).
  arduino — Arduino Uno USB serial at 9600, raw ``V:...,I:...,...`` lines.

Dashboard commands on ``prime-factory/control`` are written back to the same
USB port, so REMOTE speed and RUN/STOP keep working exactly as before.

Nothing in app.py, mqtt_subscriber.py or the existing Wi-Fi path is changed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, Dict, Optional, Tuple

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - pyserial is in requirements.txt
    serial = None
    list_ports = None

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover - paho-mqtt is in requirements.txt
    mqtt = None


TOPIC_DATA = "prime-factory/data"
TOPIC_STATUS = "prime-factory/status"
TOPIC_CONTROL = "prime-factory/control"
CLIENT_ID = "prime_usb_bridge"


def parse_arduino_line(line: str) -> Optional[Dict[str, Any]]:
    """Parse the Arduino telemetry contract into the ESP JSON field names."""
    line = (line or "").strip()
    if not line.startswith("V:"):
        return None

    fields: Dict[str, str] = {}
    for part in line.split(","):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        fields[key.strip()] = value.strip()

    required = ("V", "I", "VIB", "SPD")
    if any(key not in fields for key in required):
        return None

    def number(key: str, default: float = 0.0) -> float:
        try:
            return float(fields[key])
        except (KeyError, TypeError, ValueError):
            return default

    temp_raw = fields.get("TEMP", "NULL").strip()
    temp: Optional[float] = None
    if temp_raw and temp_raw[0] not in ("N", "n"):
        try:
            parsed = float(temp_raw)
            if -55.0 < parsed < 125.0:
                temp = parsed
        except ValueError:
            temp = None

    mode_raw = fields.get("MODE", "L").strip().upper()
    mode = "REMOTE" if mode_raw.startswith("R") else "LOCAL"
    running = fields.get("RUN", "0").strip() == "1"
    speed = int(number("SPD"))
    speed = max(0, min(100, speed))

    return {
        "voltage_v": round(number("V"), 1),
        "current_a": round(number("I") / 1000.0, 3),  # Arduino sends mA
        "vibration_ms2": round(number("VIB"), 2),
        "speed_pct": speed,
        "control_mode": mode,
        "control_speed_pct": speed if mode == "REMOTE" else 0,
        "temp": temp,
        "status": "RUNNING" if running else "IDLE",
    }


def build_payload(parsed: Dict[str, Any], uptime_ms: int = 0) -> Dict[str, Any]:
    """Build the same MQTT payload the ESP firmware publishes."""
    return {
        "device": CLIENT_ID,
        "uptime_ms": int(uptime_ms),
        "voltage_v": parsed["voltage_v"],
        "current_a": parsed["current_a"],
        "vibration_ms2": parsed["vibration_ms2"],
        "speed_pct": parsed["speed_pct"],
        "control_mode": parsed["control_mode"],
        "control_speed_pct": parsed["control_speed_pct"],
        "duplicate": False,          # every USB line is a fresh Arduino sample
        "weight": None,
        "temp": parsed["temp"],
        "status": parsed["status"],
        "error": None,
        "motor_current": None,
        "servo_angle": None,
    }


def _read_prefix(port: str, baud: int, prefixes: Tuple[str, ...],
                 wait_seconds: float = 2.5) -> Optional[str]:
    """Open a port briefly and return the first line matching a known prefix."""
    if serial is None:
        return None
    probe = None
    try:
        probe = serial.Serial(port, baudrate=baud, timeout=0.4)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            raw = probe.readline().decode("utf-8", errors="ignore").strip()
            for prefix in prefixes:
                if raw.startswith(prefix):
                    return raw
    except Exception:
        return None
    finally:
        if probe is not None:
            try:
                probe.close()
            except Exception:
                pass
    return None


def detect_source(explicit_port: Optional[str], explicit_mode: str
                  ) -> Tuple[str, int, str]:
    """Find a USB port that is actually emitting telemetry."""
    if explicit_port:
        baud = 9600 if explicit_mode == "arduino" else 115200
        return explicit_port, baud, explicit_mode
    if serial is None or list_ports is None:
        raise RuntimeError("pyserial is required: pip install pyserial")

    candidates = [(p.device, p.description) for p in list_ports.comports()]
    if not candidates:
        raise RuntimeError("No serial ports found. Connect the ESP or Arduino by USB.")

    # ESP first (the preferred demo source), then bare Arduino.
    for port, _description in candidates:
        if _read_prefix(port, 115200, ("[T] ",)):
            return port, 115200, "esp"
    for port, _description in candidates:
        if _read_prefix(port, 9600, ("V:",)):
            return port, 9600, "arduino"
    raise RuntimeError(
        "No telemetry found on any USB port. Upload the new ESP sketch "
        "(it prints [T] lines) or connect the Arduino directly."
    )


def make_client(mqtt_host: str, mqtt_port: int, ser: Any) -> Any:
    """Create the MQTT client with LWT, status and control forwarding."""
    if mqtt is None:
        raise RuntimeError("paho-mqtt is required: pip install paho-mqtt")

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=CLIENT_ID,
        clean_session=True,
    )
    client.will_set(TOPIC_STATUS, payload="OFFLINE", qos=1, retain=True)

    def on_connect(_client, _userdata, _flags, _reason_code, *_rest):
        _client.publish(TOPIC_STATUS, "ONLINE", qos=1, retain=True)
        _client.subscribe(TOPIC_CONTROL, qos=1)
        print("[bridge] MQTT connected — status ONLINE, control subscribed")

    def on_message(_client, _userdata, msg):
        command = msg.payload.decode("utf-8", errors="ignore").strip()
        if not command:
            return
        try:
            ser.write((command + "\n").encode("ascii"))
            ser.flush()
            print(f"[bridge] command -> USB: {command}")
        except Exception as exc:  # pragma: no cover - hardware failure
            print(f"[bridge] USB write failed: {exc}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(mqtt_host, mqtt_port, keepalive=60)
    return client


def run(args: argparse.Namespace) -> int:
    if serial is None:
        raise RuntimeError("pyserial is required: pip install pyserial")

    port, baud, mode = detect_source(args.port, args.mode)
    print(f"[bridge] source={mode} port={port} baud={baud}")
    ser = serial.Serial(port, baudrate=baud, timeout=1)
    started = time.monotonic()

    client = make_client(args.mqtt_host, args.mqtt_port, ser)
    client.loop_start()

    prefix = "[T] " if mode == "esp" else ""
    print("[bridge] ready — publish telemetry to " + TOPIC_DATA)
    try:
        while True:
            line = ser.readline().decode("utf-8", errors="ignore").strip()
            if not line or (prefix and not line.startswith(prefix)):
                continue
            raw = line[len(prefix):] if prefix else line
            parsed = parse_arduino_line(raw)
            if parsed is None:
                continue
            payload = build_payload(parsed, int((time.monotonic() - started) * 1000))
            client.publish(TOPIC_DATA, json.dumps(payload), qos=1, retain=False)
            print(f"[bridge] data <- USB: {payload['voltage_v']}V "
                  f"{payload['current_a']}A {payload['status']}")
    except KeyboardInterrupt:
        pass
    finally:
        client.publish(TOPIC_STATUS, "OFFLINE", qos=1, retain=True)
        time.sleep(0.2)
        client.loop_stop()
        client.disconnect()
        ser.close()
        print("[bridge] stopped — status OFFLINE")
    return 0


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="COM port (auto-detect when omitted)")
    parser.add_argument("--mode", choices=("auto", "esp", "arduino"),
                        default="auto", help="serial source (default: auto)")
    parser.add_argument("--mqtt-host", default="127.0.0.1")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    try:
        sys.exit(run(args))
    except Exception as exc:
        print(f"[bridge] ERROR: {exc}")
        sys.exit(1)
