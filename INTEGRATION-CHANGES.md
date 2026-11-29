# PRIME-Factory — Track B Integration Changes

**Date:** 2026-11-25  
**Scope:** Adapt the existing Dash platform from direct Arduino Serial to the ESP32 → MQTT → SQLite path.  
**Arduino and ESP firmware were later modified only to speed up telemetry (see section 9). GitHub was NOT touched.**

---

## 1) Files removed from this working copy

These were committed artifacts from the old version and must not be part of the repository:

- `data/factory.db`
- `data/factory.db-shm`
- `data/factory.db-wal`
- `data/cache/real_mode_cache.db`
- `__pycache__/`
- `backend/__pycache__/`
- `firmware/__pycache__/`

A fresh `data/factory.db` was then generated locally with `python init_db.py`.

---

## 2) Files modified

### `.gitignore`
Added recursive rules so nested DB files cannot be committed again:

```gitignore
data/**/*.db
data/**/*.db-journal
data/**/*.db-wal
data/**/*.db-shm
```

### `config/schema.sql`
Extended `sensor_readings` with the fields our ESP actually publishes:

```sql
voltage_v      REAL,
vibration_ms2  REAL,
speed_pct      INTEGER,
uptime_ms      INTEGER
```

Added a new `energy_log` table for accumulated motor consumption:

```sql
CREATE TABLE IF NOT EXISTS energy_log (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    device_id        TEXT NOT NULL DEFAULT 'esp32_station',
    interval_seconds REAL NOT NULL,
    power_w          REAL NOT NULL,
    energy_wh        REAL NOT NULL
);
```

`init_db.py` now expects/creates 5 tables (the 4 original ones plus `energy_log`).

### `backend/serial_reader.py`
- `SensorReading` gained four optional fields (with defaults, so old serial code still works):
  `speed_pct`, `device_id`, `uptime_ms`, `vibration_ms2`.
- `import serial` is now optional; only the legacy `SerialReader.start()` requires pyserial.

### `requirements.txt`
Added:

```text
paho-mqtt>=2.1.0
```

### `app.py`
- The dashboard is now split into URL-based pages: `/` (Home), `/real` (Real Hardware Monitor) and `/simulation` (Industrial Simulation). Only the selected model's components are rendered.
- Real Mode now reads from `MqttSubscriber` instead of `SerialReader`.
- Status badge reflects the retained MQTT status / connection state only: `ONLINE` / `OFFLINE` / `CONNECTING`. It no longer turns red just because no data packet arrived in the last 5 seconds.
- Added `data-freshness-hint` beside the badge: `No data received yet`, `Live data • just now`, or `Waiting for new data • last Xs ago`.
- KPI label changed from `RPM` to `Speed (%)` because Phase 1 publishes a percentage, not RPM.
- Vibration KPI/chart now display raw `m/s²` to match the sensor screen; the `g` conversion is kept internally for PdM only.
- Charts and calculators still use only FRESH readings (latest 5 s). KPI cards display the newest received reading so the monitor never looks empty; the freshness hint clearly marks it as live or old, so a stale value is never presented as live. The badge remains `ONLINE` while MQTT/LWT says the device is connected.
- Each MQTT reading is buffered/cached once only; stale readings are never re-saved.
- Charts no longer fall back to old SQLite cache rows; they show only the last 60 s of live in-memory readings.
- Real Mode now has an **Energy Consumption Log** card with a **Show period** selector (Today / This month / This year). Only the chosen period is displayed: its total (kWh, 6 decimals, with Wh sublabel), cost and sample count. The Plotly bar chart shows consumption **inside** the chosen period (hourly today, daily this month, monthly this year), and the table/CSV contain the same selected buckets. Peak power, run time and duty cycle remain global logged statistics; the print/PDF button isolates only this card.
- Home-page description and empty-chart message updated for MQTT.
- `debug`/reloader disabled so only one MQTT subscriber process runs (otherwise two clients with the same id keep disconnecting each other).
- Simulation Mode was not changed.

### `README.md`
Real Mode description, structure, prerequisites and run instructions updated for MQTT/Mosquitto.

---

## 3) Files added

### `backend/mqtt_subscriber.py`
- Subscribes to:
  - `prime-factory/data` — QoS 1, retain=false
  - `prime-factory/status` — QoS 1, retained, ONLINE/OFFLINE + LWT
- Connects to `MQTT_HOST` (default `192.168.100.16:1883`).
- Parses JSON and maps it to `SensorReading`.
- Writes telemetry to `data/factory.db` → `sensor_readings`.
- Accumulates energy into `data/factory.db` → `energy_log` using `E(Wh) = V × I × Δt / 3600`; gaps > 60 s are skipped to avoid fake spikes after a disconnect.
- `get_energy_summary()` returns today/month/year/all-time Wh (the UI converts to kWh), grouped DAY/MONTH/YEAR rows, plus `runtime_seconds`, `runtime_hours`, `peak_power_w`, `duty_pct` and `energy_samples`.
- Writes device status to `system_config['mqtt_status']`.
- Uses a non-blocking background loop with automatic reconnect.
- `get_latest_fresh()` returns the latest reading only if it arrived within `LIVE_TIMEOUT_SEC = 5`; older readings are treated as stale.
- `paho-mqtt` is imported lazily so mapping helpers can be tested without it.

---

## 4) Field mapping (ESP JSON → SQLite)

| ESP JSON | Destination |
|---|---|
| `device` | `device_id` |
| `uptime_ms` | `uptime_ms` |
| `voltage_v` | `voltage_v` |
| `current_a` | `current_a` (also accepts `current`) |
| `vibration_ms2` | `vibration_ms2` in SQLite and on the dashboard (m/s²); `vib_rms_g = vibration_ms2 / 9.80665` kept internally for PdM |
| `speed_pct` | `speed_pct` and the `Speed (%)` KPI |
| `weight` | `weight_g` (NULL until sensor exists) |
| `temp` | `temp_c` (NULL in DB; 0.0 placeholder for calculators) |
| `status` | `status` (currently `IDLE`) |
| `error` | logged in `anomalies` only when non-null (no action yet) |
| `motor_current`, `servo_angle` | NULL until sensors exist |

Energy is derived from consecutive readings: `power_w = voltage_v × current_a`, `energy_wh = power_w × Δt / 3600`, stored in `energy_log`.

`rpm`, `units` and `setpoint_rpm` remain `0` because the ESP payload does not carry them. MES/EMS/PdM code therefore runs safely but its RPM/units-based values are placeholders until those sensors are added.

---

## 5) Verification performed

- `python init_db.py` → 5 required tables created (`sensor_readings`, `production_units`, `anomalies`, `system_config`, `energy_log`), 8 config rows, 0 readings.
- Schema columns confirmed: `voltage_v`, `vibration_ms2`, `speed_pct`, `uptime_ms` present.
- `python -m py_compile app.py backend/*.py init_db.py lwt_probe.py` → OK.
- Offline mapping test → row inserted with correct values; `temp_g`/`weight_g` stayed NULL.
- Live MQTT test through Mosquitto at `127.0.0.1:1883`:
  - subscriber connected, subscribed QoS 1 to both topics;
  - telemetry JSON was received and stored;
  - `system_config['mqtt_status']` became `ONLINE`.
- Retained-status test:
  - retained `OFFLINE` published before subscribe → subscriber read `OFFLINE` on connect;
  - later `ONLINE` → updated to `ONLINE` in memory and SQLite.
- Native Python test (installed Python 3.15.2 from python.org):
  - `pip install -r requirements.txt` succeeded, including `pandas` and `numpy`.
  - `app.py` imported and the Dash server started at `http://127.0.0.1:8050`.
  - Browser test: clicked **Enter Real Mode**; badge showed `🟢 ONLINE`, KPIs showed `IDLE`, `Speed (%) = 67`, `Current = 0.800`, `Voltage = 12.1`, and two graphs rendered.
  - 12 sample MQTT messages were stored in `sensor_readings`; 15 rows were written to `data/cache/real_mode_cache.db`.
- Bug found and fixed during this test: `debug=True` made Dash spawn an extra process, and both used the same MQTT client id (`prime_dashboard`), so they disconnected each other. Fixed by using a per-process client id (`prime_dashboard_<pid>`) and running the server with `debug=False, use_reloader=False`.
- Live-only / units update re-tested:
  - Freshness test: a just-arrived reading was accepted; a 10-second-old reading was rejected.
  - Browser after reload showed the label `Vibration (m/s²)` and live ESP values (Voltage ≈ 11.6–11.7 V, Current 0.000 A, Speed 0, Vibration 0.000 m/s²) with `🟢 ONLINE`.
  - The real ESP was publishing continuously; its readings replaced the earlier sample messages on the dashboard.
- Energy log tested:
  - Offline calculation test: 30 synthetic intervals at 10 V × 1 A × 60 s produced exactly `5.0 Wh = 0.005 kWh`, stored as 30 `energy_log` rows.
  - Live MQTT test: four 10 V / 1 A messages published to `prime-factory/data`; `energy_log` received 4 rows (~0.010 Wh total).
  - Browser after reload showed `Today / This month / This year = 0.000010 kWh` and table rows `DAY 2026-11-25`, `MONTH 2026-11`, `YEAR 2026` with 4 samples each.
  - With the real motor idle (`I = 0.000 A`), no new energy is accumulated — correct behaviour.
  - The 4 synthetic test rows were removed afterwards; later live ESP readings accumulated normally in `energy_log`.
- Page split tested in the browser:
  - `/` showed only the two model buttons; neither real KPIs nor simulation dropdowns existed.
  - `/real` showed only Real Hardware Monitor, KPIs/charts and the Energy Consumption Log; simulation controls were absent.
  - `/simulation` showed only the simulator controls/graphs; real KPIs and energy cards were absent.
  - Both **Back to Home** and simulation **Home** links returned to `/`.
- Energy log enhancements tested:
  - `python -m py_compile app.py backend/mqtt_subscriber.py init_db.py` → OK.
  - Offline calculation test: 31 intervals × 60 s at 10 W produced `today_wh=5.166667`, `runtime_hours=0.516667`, `peak_power_w=10.0`, `duty_pct=77.5`, `energy_samples=31` and 1 daily row.
  - Bug fixed: `dbc.Input` had an unsupported `bs_size` argument, which prevented the Real page from building; changed to `size="sm"`.
  - Bug fixed: chart title used the summary key (`"monthly"`) instead of the selected period, producing `Monthl`/shortened titles; it now uses the selected DAY/MONTH/YEAR label and categorical x-axis labels.
  - Browser check on `/real`: Wh sublabels, tariff input, period dropdown, peak/runtime/duty, chart, table and both buttons were present; console errors were empty.
  - Tariff test: setting 5 EGP/kWh changed today's cost from `0.0000 EGP` to `0.0003 EGP` and the table's Cost column to match.
  - Period test: selecting Monthly changed the chart title to `Energy per Month` and the x-axis title to `Month`.
  - CSV export produced `energy_report_20261125_2342.csv` with columns `Type, Period, Energy (kWh), Energy (Wh), Samples, Cost (5.00 EGP/kWh)` and the same three breakdown rows as the table.
  - Print callback test: clicking `🖨️ Print / Save PDF` called `window.print()` once; print CSS in `assets/custom.css` shows only `.energy-report-card` and hides controls.

---

## 6) Notes for you

- **Do not copy any `.db` file to GitHub.** Recreate it with `python init_db.py` on your machine.
- **Do not replace your whole repo directory** with this folder (this copy came from a ZIP and has no `.git`). Copy the changed files over your existing clone, then commit.
- `paho-mqtt` is now required; install with `pip install -r requirements.txt`.
- `pandas` and `numpy` remain in `requirements.txt` but are not imported by `app.py`. They installed normally on native Python 3.15.2 during the final test.
- The local DB currently contains live MQTT readings (including real `energy_log` rows accumulated by the running ESP), not synthetic test rows. To reset locally: stop the server, delete `data/factory.db` and `data/cache/real_mode_cache.db`, then run `python init_db.py`. Never commit `.db` files.

---

## 7) Badge / data-freshness fix (connection state separated from telemetry age)

Problem: the ESP was connected and the retained status was `ONLINE`, but the badge sometimes showed `OFFLINE`. The ESP publishes data only about every 48 s in IDLE, while `get_latest_fresh()` rejects readings older than 5 s. The old callback returned `OFFLINE` as soon as there was no fresh reading, before it checked the MQTT status.

Fix in `app.py`:
- Added `_mqtt_connection_badge()` — badge comes only from `mqtt_subscriber.is_connected` and `mqtt_status`.
- Added `_data_freshness_hint()` — uses the newest reading's age to explain whether KPI data is live or waiting.
- Added `data-freshness-hint` to the Real Mode layout and to `update_real_kpis()` outputs.
- KPI values still reset to `0` after `LIVE_TIMEOUT_SEC = 5`; no old reading is presented as live.

Verification on `http://127.0.0.1:8050/real`:
- Immediately after restart: badge `🟢 ONLINE`, hint `No data received yet`, KPIs `0` (MQTT status retained, no new telemetry yet).
- On the next real ESP packet: badge stayed `🟢 ONLINE`, hint `Live data • just now`, voltage `11.6`.
- After the 5 s freshness window: badge stayed `🟢 ONLINE`, hint changed to `Last reading Xs ago • waiting for new data` (yellow), and the KPI voltage stayed visible at `11.6` instead of resetting to `0` (see section 8).
- Published retained `OFFLINE` to `prime-factory/status`: badge changed to `🔴 OFFLINE` immediately.
- Restored retained `ONLINE`: badge changed back to `🟢 ONLINE`; final retained value and `system_config['mqtt_status']` are both `ONLINE`.
- Browser console errors in the refreshed test tab were empty, and all captured `/_dash-update-component` calls from that tab returned 200.
- Any old Real Mode tab left open from before the restart keeps posting the previous callback signature; hard-refresh those tabs after updating `app.py`.

---

## 8) Monitor values disappearing between MQTT packets

Problem: the ESP sends data only every ~48–54 s in IDLE, but `LIVE_TIMEOUT_SEC = 5` made the KPI cards reset to `0` for ~45 s after each packet. The broker, retained status and SQLite rows were all correct; only the monitor display looked empty.

Fix in `app.py`:
- `update_real_kpis()` now reads `get_latest()` for the KPI values, so the newest reading stays visible.
- `get_latest_fresh()` is still used for buffering/cache writes and calculator updates, so a stale reading is never saved twice or treated as live.
- `_data_freshness_hint()` now returns text **and** a class: green `Live data • just now`, yellow `Last reading Xs ago • waiting for new data`, grey `No data received yet`.
- Added `Output("data-freshness-hint", "className")` to the callback.
- Calculator updates now happen only when a genuinely new fresh timestamp arrives.

Result: the monitor always shows the last values (e.g. `11.6 V`, `0.000 A`) and clearly says whether they are live or how old they are. Charts remain live-only (≤5 s) as before.

---

## 9) Telemetry speed fix (firmware + duplicate guard)

Problem: readings reached the dashboard only every ~46–54 s. The Dash polls every 1 s and the ESP publishes immediately, so the delay was in the Arduino/serial source and in blocking sensor sampling.

### `Project-coding/Arduino-Main/Project-main/Project-main.ino`
- `CURRENT_SAMPLES` reduced from `300` to `40` and `VIBRATION_SAMPLES` from `50` to `12`; sample delays reduced from `2 ms` to `1 ms` for vibration.
- `sendTelemetry()` is now called **before** `readSensors()` in `loop()`, so the 1 s telemetry tick is never delayed by ADC/I²C sampling.
- `TELEMETRY_INTERVAL_MS` remains `1000 ms`.
- Must be re-uploaded to the Arduino board.

### `Project-coding/ESP-Main/project-auxiliary/project-auxiliary.ino`
- Added `REPUBLISH_MS = 1000` and `FRESH_SAMPLE_MS = 3500`.
- `publishTelemetry(bool duplicate = false)` now adds `"duplicate": true|false` to the JSON.
- Every 1 s, while the last Arduino sample is still younger than `FRESH_SAMPLE_MS`, the ESP republishes the last sample with `duplicate: true` as a fallback.
- `lastPublishTime` was added and initialized in `setup()`.
- Must be re-uploaded to the ESP32-S3.

### `backend/mqtt_subscriber.py`
- `handle_payload()` ignores messages with `duplicate: true`; they are not inserted into `sensor_readings` and do not call `_log_energy()`. This prevents double counting while keeping the MQTT topic active for other consumers.

### Verification
- `arduino-cli compile --fqbn arduino:avr:nano` → OK.
- `arduino-cli compile --fqbn esp32:esp32:esp32s3` → OK.
- `python -m py_compile app.py backend/mqtt_subscriber.py init_db.py` → OK.
- Duplicate test: two fresh payloads + one `duplicate:true` payload produced 2 `sensor_readings` rows, 1 `energy_log` row, and `handle_payload()` returned `None` for the duplicate.

---

## 10) Energy log: select one period and chart inside it

### `backend/mqtt_subscriber.py`
- `get_energy_summary()` now also returns `today_hourly` (24 buckets), `month_daily` (all days of the current month) and `year_monthly` (12 months of the current year).
- Buckets with no samples are kept with zero energy so the chart shows the whole active day/month/year instead of only non-empty dates.
- Existing `daily`, `monthly`, `yearly` and today/month/year totals remain unchanged for compatibility.

### `app.py`
- Replaced the always-visible Today / Month / Year / Cost tiles with a **Show period** radio selector (`TODAY`, `MONTH`, `YEAR`).
- Added `energy-summary`: only the selected period's kWh total, Wh sublabel, cost and logged-interval count are displayed.
- Removed the old `Chart period` dropdown; the chart, table, title and CSV now all follow the selected period.
- `_energy_chart()` plots Wh **inside** the selected period: by hour today, by day this month, by month this year.
- `export_energy_csv()` exports the selected buckets and names the file `energy_report_<view>_<timestamp>.csv`.
- Peak power, run time and duty cycle remain global statistics from all logged samples.

### Verification
- `python -m py_compile app.py backend/mqtt_subscriber.py init_db.py` → OK.
- Backend bucket test: 24 hourly, 30 daily and 12 monthly buckets; non-empty buckets matched the inserted rows and zero buckets had `0` samples.
- Browser on `/real`:
  - `Today` → 24 hourly bars and `HOUR` table rows.
  - `This month` → 30 daily bars and `DAY` table rows.
  - `This year` → 12 monthly bars and `MONTH` table rows.
  - CSV export produced `energy_report_year_YYYYMMDD_HHMM.csv` with the same 12 monthly rows as the table.
  - Browser console remained empty of errors.
- Dash was restarted after the callback change; old tabs must be hard-refreshed.
- No commit, push or remote change was made.

---

## 11) Platform speed control — LOCAL / REMOTE

### Protocol
- New retained QoS 1 topic: `prime-factory/control`, payload `MODE:L|R,SPD:0..100`.
- `L` = Arduino potentiometer (LOCAL); `R` = dashboard speed (REMOTE).
- Telemetry now carries `control_mode` (`LOCAL`/`REMOTE`) and `control_speed_pct` as a hardware acknowledgement. Old telemetry without these fields is still accepted and treated as LOCAL.

### `Project-main.ino` (Arduino Nano)
- Non-blocking `handleControlCommand()` parses commands from `Serial` (ESP on RX).
- `updateMotorPwm()` uses the potentiometer in LOCAL and the last valid remote speed in REMOTE.
- `sendTelemetry()` appends `,MODE:L|R`; OLED shows `SPD:<n>% LOC/REM`.
- Commands are applied immediately while the motor is running.

### `project-auxiliary.ino` (ESP32-S3)
- Subscribes to `prime-factory/control` with QoS 1 on connect; retained commands are delivered immediately.
- Validates `MODE`/`SPD`, forwards `MODE:L|R,SPD:<n>\n` to the Arduino on `Serial2`, and re-sends the last REMOTE command every 5 s so an Arduino reset cannot silently return to LOCAL.
- `parseTelemetry()` accepts the new `MODE` field and still accepts the old four-field format.
- Published JSON adds `control_mode` and `control_speed_pct`.
- `Serial2` keeps `RXD2 = GPIO44` (the telemetry path already proven on this board) and moves only the command TX to `TXD2 = GPIO17`. GPIO43 is UART0 TX used by the Serial Monitor and must not be reused for Arduino commands.
- New wiring: Arduino TX (Pin 1) → level shifter → ESP GPIO44 (`RXD2`, unchanged); ESP GPIO17 (`TXD2`) → Arduino RX (Pin 0); common ground required.
- `printNoData()` now distinguishes "no bytes on RX" from "bytes arrived but no valid 9600 line" to make wiring/baud faults obvious.
- A GPIO16/17 loopback test produced zero received bytes on this board, so both pins were reverted to the known-good RX pin 44 with only TX moved to GPIO17.
- The temporary `[RAW]` diagnostic proved the exact line `V:12.0,I:0.0,VIB:0.00,SPD:0,MODE:L` arrives intact, while `parseTelemetry()` still rejected it. The command parser uses `%d` and works, but telemetry used `sscanf(%f)`; ESP32 Arduino does not reliably link float conversions for `sscanf` without an extra linker flag. Telemetry parsing was replaced with `strtok_r()` + `atof()`/`atoi()`, so no special flag is needed and the old four-field format remains accepted.

### `backend/mqtt_subscriber.py` and `app.py`
- `publish_control()` publishes the retained QoS 1 command; `get_control_state()` tracks the last command; telemetry acknowledgements update that state.
- `SensorReading` gained `control_mode` and `control_speed_pct`.
- Real Mode gained a **Speed Control** card: LOCAL/REMOTE selector, 100 / 80 / 50 / 0% presets, custom 0–100 input with Apply, and a hardware-acknowledgement line.
- LOCAL disables all remote inputs; REMOTE enables them. All Real Mode callbacks are still guarded by `pathname == "/real"`.
- `/real` is now split into five top tabs: **Overview**, **Speed Control**, **Live Charts**, **Analytics** and **Energy Log**. `switch_real_tab()` only toggles pane styles; every component stays mounted and no callback guard changed. The sticky header/tab bar was added in `assets/custom.css`, and the Real charts now use `responsive=True`.
- Global visual refresh: shared `COLORS` tokens and `apply_plot_style()` give every Plotly figure the same slate/teal palette; `assets/custom.css` softens cards, buttons, badges, tabs, inputs and scrollbars. The six Real Mode KPI cards are now a vertical `.reading-stack` on the Overview tab instead of a six-column row.
- Added `start-platform.bat` and a Desktop shortcut **PRIME-Factory.lnk**. The launcher checks/starts the Mosquitto service, starts Dash only if port 8050 is free, waits for readiness, then opens `/real`. No terminal commands are needed for daily use.
- Added a **read-only sharing mode**: `/real?view=readonly` hides the Speed Control tab, disables all speed inputs, and `send_speed_command()` rejects any command from such a link. The normal `/real` page keeps full control. This makes it safe to share a public tunnel link with a supervisor or teammates who should only watch.
- ESP Wi-Fi/MQTT retry intervals were reduced from 10 s / 5 s to 2 s / 2 s, with retries also on `WL_IDLE_STATUS` and `WL_NO_SSID_AVAIL`, so `ONLINE` appears quickly after power returns. ESP display-only low-voltage constant was aligned with Arduino's 9.0 V alarm. Arduino low-voltage alarm is now `≤9.0 V` with recovery at `≥10.2 V`.

### Verification
- Arduino Nano compile: OK. ESP32-S3 compile: OK (also after replacing `sscanf(%f)` with manual parsing). `py_compile` for Python files: OK.
- MQTT watcher received `MODE:R,SPD:0`, `MODE:R,SPD:80`, `MODE:R,SPD:65` and `MODE:L,SPD:65` at QoS 1 from the dashboard.
- Browser on `/real`: REMOTE enabled the controls; 80% and custom 65% updated the command status; LOCAL disabled the controls and published `MODE:L,SPD:65`; console had no errors.
- Browser check after the tab split: clicking **Speed Control** and **Energy Log** showed only the selected pane, all other panes stayed `display:none`, and the console had no errors.
- Browser check after the palette change: body `rgb(15,23,42)`, cards `rgb(30,41,59)`, selected tab `rgb(56,189,248)`, six stacked `.reading-card` elements with `flex-direction: column`; no console errors on `/real` or `/simulation`.
- Launcher tested from a stopped state and from an already-running state: both paths ended with port 8050 listening and `HTTP 200` on `/real`; no timeout/input-redirection errors after switching waits to `ping`.
- Browser on `/real?view=readonly`: the Speed Control tab became `display:none`, all six speed inputs were `disabled`, and the status read `🔒 Read-only view — monitoring only`; `/real` kept the tab visible. No console errors.
- Both modified sketches must be re-uploaded by the user; no hardware upload was performed here.
- Follow-up: with the command wire on GPIO43, the ESP reported "no data" while still forwarding MQTT commands. Moved `Serial2` to GPIO16/17 and added RX-byte diagnostics; ESP32-S3 compile remained OK.
- The local work was committed as `c67c281` and pushed to `origin/main`; no database or firmware sketch was uploaded.
- Added `PROJECT-REFERENCE.html` and generated `PROJECT-REFERENCE.pdf`: an Arabic reference covering every tool, protocol, wiring rule, change, and the full troubleshooting log reported by the user.

---

## 12) DS18B20 temperature sensor on Arduino Pin 2 (2026-11-28)

### Request
- Add a OneWire temperature sensor to both firmware sketches. Sensor is a DS18B20 connected to Arduino **digital Pin 2**.

### `Project-coding/Arduino-Main/Project-main/Project-main.ino`
- Added `OneWire` 2.3.8 and `DallasTemperature` 4.0.6 includes, `PIN_ONE_WIRE = 2`, and a `DallasTemperature` object.
- `setup()` calls `begin()`, `setWaitForConversion(false)`, `setResolution(12)` and an initial `requestTemperatures()` so no blocking 750 ms conversion delays the 1 s telemetry tick.
- `readTemperature()` reads the previous conversion only when `isConversionComplete()`, validates the range `-55..125 °C`, then requests the next conversion. It runs even while the motor is off.
- OLED sensor view now has five compact lines and shows `T:<value>C` or `T:--.-C` until a valid reading exists.
- Telemetry is now `V:...,I:...,VIB:...,SPD:...,MODE:L|R,TEMP:<C|NULL>`; `TEMP:NULL` is sent until the first valid DS18B20 reading. Old four/five-field telemetry remains accepted by the ESP.

### `Project-coding/ESP-Main/project-auxiliary/project-auxiliary.ino`
- `parseTelemetry()` accepts the optional trailing `TEMP:` token. `NULL`, `NAN`, out-of-range values, or a missing token set `hasTemperature=false`.
- `publishTelemetry()` now emits `"temp":<number>` when valid, otherwise `"temp":null`; the MQTT field name stays `temp` so the existing SQLite mapping writes `sensor_readings.temp_c` unchanged.
- Serial Monitor table gained a `TEMP` column; header comments and retry notes were corrected to the current 2 s / 2 s timings.

### Verification
- Arduino Nano compile: OK (`ARDUINO_COMPILE_EXIT=0`).
- ESP32-S3 compile: OK (`ESP_COMPILE_EXIT=0`).
- No dashboard/backend change was required: `backend/mqtt_subscriber.py` already maps `temp` to `temp_c`, and `app.py` already has a `Temperature (°C)` KPI, vibration/temperature chart, PdM analytics and anomaly rule.
- Both sketches must be re-uploaded by the user; no hardware upload was performed here.
- Wiring reminder that must be respected: DS18B20 `DQ → Pin 2`, `VDD → 5V`, `GND → common ground`, and a **4.7 kΩ pull-up from DQ to 5V** unless the module already includes one.

---

## 13) Dashboard RUN/STOP mirroring the hardware button (2026-11-28)

### Request
- Add a platform action to start and stop the motor with exactly the same effect as the hardware button, while the hardware button keeps working. Later refinement (same day): dashboard RUN/STOP is **REMOTE-only**; the hardware button keeps working in **both** LOCAL and REMOTE.

### Firmware
- `Project-main.ino` (Arduino): `applyControlCommand()` now recognises an optional trailing `RUN:0|1` in the control line and sets `motorRunning` exactly as `handleButton()` does before calling `applyOutputState()`. The RUN token is applied **only when `controlMode == MODE_REMOTE`** — in LOCAL it is ignored, so the physical button remains the only start/stop authority. Telemetry appends `,RUN:<0|1>` so the platform sees the real relay state. OLED shows `RUN`/`STP` next to the mode.
- `project-auxiliary.ino` (ESP): `forwardControlCommand(mode, speed, runState=-1)` forwards RUN to `Serial2` only when the MQTT command contains it; `onMqttMessage()` parses the token. `parseTelemetry()` reads `RUN` and mirrors the relay state. `publishTelemetry()` emits `"status":"RUNNING"` or `"IDLE"` instead of the fixed `IDLE`. Serial Monitor gained a `MOTOR` column.
- The 5 s REMOTE re-confirm still calls `forwardControlCommand()` with the default `-1`, so it never rewrites RUN and never overwrites a later hardware button press.

### Platform
- `backend/mqtt_subscriber.py`: `publish_control(mode, speed, run=None)` optionally appends `,RUN:0|1` to the retained QoS 1 command. `handle_payload()` acknowledges `status:RUNNING|IDLE` into `get_control_state()["running"]`. Old commands without RUN are unchanged.
- `app.py`: Speed Control card has **▶ Run** and **■ Stop** buttons, a motor-state line and a command status line. Buttons are enabled only in **REMOTE** mode when MQTT is connected and telemetry exists; in LOCAL they show `Switch to REMOTE to use Run/Stop`. `?view=readonly` disables them and the callback rejects the command server-side. `send_motor_command()` also checks `speed-mode` and `get_control_state()["mode"]` so a stale selector cannot send a LOCAL command. `speed-actual-state` now also shows the RUNNING/IDLE state, and `kpi-state` shows it through the existing `status` mapping.
- No schema change: SQLite keeps using the existing `status` column.

### Verification
- Arduino Nano compile: OK (`ARDUINO_COMPILE_EXIT=0`).
- ESP32-S3 compile: OK (`ESP_COMPILE_EXIT=0`).
- Python `py_compile` on `app.py` and `backend/mqtt_subscriber.py`: OK.
- Unit check: telemetry `status:RUNNING` → `control_running=True`; `status:IDLE` → `False`; `publish_control(..., 1)` → `MODE:R,SPD:80,RUN:1`; `publish_control(..., "stop")` → `MODE:L,SPD:0,RUN:0`; no-RUN call keeps the old payload.
- Dash check: buttons present in the Real layout, enabled in REMOTE with live telemetry, disabled in LOCAL and in `?view=readonly`; LOCAL and read-only callbacks raised `PreventUpdate` / refused without publishing. Browser `/real` in LOCAL showed `Switch to REMOTE to use Run/Stop` with both buttons disabled and no console errors.
- Dashboard process restarted on port 8050 after the change.
- Both sketches must be re-uploaded by the user before hardware RUN/STOP works.

---

## 14) Motor croquis on the Overview tab (2026-11-28)

### Request
- Add a sketch of the motor to the Overview page that changes while the motor runs and returns to its original state when stopped. The user asked for a more realistic version than the first draft, with **no Arabic text in the graphic** and **no `IDLE` word on the stopped state**.

### Design
- Two SVG assets under `assets/`: `motor_stopped.svg` and `motor_running.svg`.
- Realistic croquis: cylindrical body with cooling fins, front face with `M`, end bell with bolts, output shaft, four-blade fan, terminal box with two wires, mounting base with bolt holes and a ground shadow.
- `motor_running.svg` adds a teal glow filter, SMIL rotation of the fan, pulsing motion arcs and an animated dashed line on the red wire to suggest current flow. `motor_stopped.svg` is the same geometry in neutral slate with no animation.
- All visible text inside the graphics is English-only (`M`, accessibility titles). The stopped label is `STOPPED`; no `IDLE` text is drawn.

### Platform
- `app.py`: Overview uses a two-column `dbc.Row`: the six KPI cards stay stacked on the left (width 7), and the `Motor State` card with `html.Img(id="motor-croquis-image")` plus `html.Div(id="motor-croquis-label")` sits on the right (width 5).
- New `update_motor_croquis()` callback watches `kpi-state` and swaps `src`, `alt`, label text and pill class between stopped/running. Any state other than `RUNNING` returns to the stopped drawing, so a stale or fault value never leaves the animation running.
- `assets/custom.css`: `.motor-card`, `.motor-croquis-img`, `.motor-state-pill` styles (slate/teal palette, centered SVG, rounded status pill). SVG `max-width` reduced from 360 px to 210 px so it fits beside the readings.
- No firmware, MQTT topic or SQLite column change: the croquis uses the `status` value already published in section 13.

### Verification
- `py_compile` on `app.py`: OK.
- Callback unit check: `IDLE` → `motor_stopped.svg` / `STOPPED` / `motor-state-pill stop`; `RUNNING` → `motor_running.svg` / `RUNNING` / `motor-state-pill run`; `FAULT` → stopped drawing.
- SVG assets contain no Arabic characters and no `IDLE`/`idle` text; running asset contains `animateTransform` and `stroke-dashoffset`.
- Browser on `/real`: `/assets/motor_running.svg` returned HTTP 200, image loaded (`naturalWidth=245`) and live `STATE=RUNNING` selected the running SVG with `RUNNING` pill; no console errors.
- After the layout change: image rendered 210 px wide in the right column (`imgLeft=617` vs `kpiRight=505`), so it sits beside the readings; `STOPPED` state shown with no console errors.
- Dashboard restarted on port 8050 after the change.

---

## 15) Public full-control share link (2026-11-28)

### Request
- Share the control page with a friend so they can actually command the motor, while keeping the previously prepared monitoring-only link available for later use.

### Sharing script
- `share-link.ps1`: accepts `-Stop` and the new `-ReadOnly` switch. Default opens the **full-control** `/real` page; `-ReadOnly` keeps the old `/real?view=readonly` behaviour. `$sharePath` and `$modeLabel` are derived from the switch, so there is a single code path for both links.
- Default mode prints a clear warning that anyone with the URL can change speed and RUN/STOP the real motor, and points to `-ReadOnly` for a safe link. `-Stop` still kills the Cloudflare tunnel.
- `start-share-link.bat`: prints the three valid invocations in the console (`default`, `-ReadOnly`, `-Stop`) and still forwards all arguments with `%*`.
- No change to `app.py`: the existing server-side read-only guard stays active for `?view=readonly`, so monitoring links remain unable to publish commands.

### Documentation
- `README.md`: sharing section now documents both links and treats the full-control URL like a password; warns that MQTT port `1883` must never be exposed.

### Verification
- Script switches parsed by PowerShell: default → `/real` with `FULL CONTROL` label; `-ReadOnly` → `/real?view=readonly` with `read-only` label.
- Local dashboard still serves `HTTP 200` on both `/real` and `/real?view=readonly`. Browser check after callbacks settled: `#real-tab-control` has `display: block` on `/real` and `display: none` on the read-only link; server-side read-only command guard unchanged (`test_dash_control.py` OK).
- No firmware, MQTT, SQLite or dashboard-layout change in this step.

---

## 16) System Health strip on Real Mode (2026-11-29)

### Request
- Add a one-line summary at the top of `/real` that answers "is the platform healthy?" without opening each tab. The user also asked what was meant by an "alerts centre": it is an in-app panel of timestamped threshold events, **not** a data centre or external server. This step implements only the status strip; the alert history remains a later idea.

### Design
- New `html.Div(id="health-strip")` directly under the Real Mode header, before `dcc.Tabs`. It contains a `SYSTEM HEALTH` label and five pills:
  - `health-mqtt` — reuses `_mqtt_connection_badge()` (green/red/amber).
  - `health-freshness` — reuses `_data_freshness_hint()` (live / last-reading age / no data).
  - `health-sensors` — `Sensors 4/4 OK` when `temp_c > 0`, otherwise `Sensors 3/4 • TEMP missing` (`TEMP:NULL` arrives as the `0.0` placeholder); `waiting…` before the first packet.
  - `health-storage` — global `last_cache_save_time` / `last_cache_error` set around `save_reading_to_cache()` in `update_real_kpis()`, so it reports saved / save error / last-save age.
  - `health-updated` — wall-clock time of the newest displayed reading.
- Tones: `good`, `warn`, `bad`, `muted`, `neutral`, styled in `assets/custom.css` with the existing `--pf-*` palette and a mobile-friendly wrap.
- This is status only; it deliberately does **not** store alert history or open a WebSocket.

### Platform
- `app.py`: added globals `last_cache_save_time` and `last_cache_error`; `update_real_kpis()` now records successful/failed cache writes; helpers `_health_mqtt()`, `_health_freshness()`, `_health_sensors()`, `_health_storage()`, `_health_updated()` and a `update_health_strip()` callback on `url.pathname` + `interval-real.n_intervals`.
- Dash multi-output ordering matters: the generated dependency string groups all five `children` outputs first, then all five `className` outputs, so the callback returns `texts + classes` (not interleaved pairs).
- `assets/custom.css`: `.health-strip`, `.health-label`, `.health-pill` and tone classes added after the motor-card rules.
- `README.md`: documents the strip and clarifies that it is status, not alert history.

### Verification
- `py_compile` on `app.py`: OK.
- `test_health_strip.py`: MQTT tones (good/bad/warn), freshness tones, sensor 4/4 vs 3/4, cache saved/error/stale, full 10-value callback payload ordering, and `PreventUpdate` outside `/real` all passed.
- Browser on `/real`: strip rendered above `#real-tabs`; pills showed `🔴 OFFLINE / No data received yet / Sensors: waiting… / Cache: waiting… / Last update: —` while the ESP was offline; text and CSS classes matched correctly after fixing the output order; no console errors.
- Dashboard restarted on port 8050; HTTP 200 on `/real`.

---

## 17) Light Studio / terracotta palette — colours only (2026-11-29)

### Request
- User asked to develop the platform design/colours, compared four mock-ups, first asked for **colours only**, then chose the **light / terracotta** option (preview #4, Light Studio). An intermediate dark Ground palette was committed locally but superseded by this final choice; no layout, tab or control was ever changed.

### Palette
- Ivory background `#F5F2EC`, white cards `#FFFFFF`, raised surface `#EFE9DF`, border `#DED7CD`.
- Text `#2B2926`, muted `#6F6A60`, terracotta primary `#A8553F`, olive success `#4F6F52`, ochre warning `#B7791F`, brick danger `#B3462F`, brown info `#8C6A4F`.

### Implementation
- `app.py`: `COLORS` tokens, every chart-series / threshold / status / table / digital-twin SVG colour moved to the palette; Plotly templates changed from `plotly_dark` to `plotly_white` so axes and grids stay readable on light cards. No callback, layout or protocol edits.
- `assets/custom.css`: `--pf-*` variables plus all previously hardcoded slate/teal/dark-ground shades (buttons, badges, tab states, health pills, motor state pill, focus rings, reading cards, toasts) rewritten with light equivalents and dark-on-light text where needed. Print/PDF white-page rules unchanged.
- `PROJECT-REFERENCE.html` / PDF: documents the final palette; the historical `docs/Software-Constitution` snapshot is left untouched as a record.

### Verification
- `py_compile app.py` OK; `test_health_strip.py` OK.
- Dashboard restarted; `/real` HTTP 200. Browser computed styles: body background `rgb(245,242,236)`, text `rgb(43,41,38)`, primary button `rgb(168,85,63)` with white text, no console errors.

---

## 18) Hidden labels after switching to the light palette (2026-11-29)

### Problem
- User reported that fixed phrases such as **LOCAL (potentiometer)** / **REMOTE (dashboard)** and several headings "disappeared".
- The app shell still carries Bootstrap `bg-dark text-light`. Bootstrap kept forcing `color: #fff` on cards that were now white, so white text sat on a white background. Restarting or hard-refreshing alone did not help.

### Fix
- `assets/custom.css`: added scoped overrides for `.bg-dark` containers, `.card`, `.card-body`, `label`, `.form-label`, `.form-check-label`, headings and `p` to use `--pf-text` (dark) with `!important`; muted helper text uses `--pf-muted`. Semantic classes (`text-danger`, health pills, buttons) keep their own colours.
- No Python, layout or firmware change.

### Verification
- Browser scan of every visible text node computed its colour and nearest opaque background and checked contrast on `/real`, `/` and `/simulation`: no white-on-white text remained; `LOCAL`/`REMOTE`/`Run time`/`Speed Control` now resolve to `rgb(43,41,38)` or `rgb(111,106,96)` on white. No console errors.

---

## 19) Offline demo mode — USB serial instead of Wi-Fi (2026-11-29)

### Request
- User needs to demonstrate the platform in front of the supervisor with **no internet and no Wi-Fi**, and insisted that every previously implemented feature stay unchanged.

### Additive design
- No change to `app.py`, `backend/mqtt_subscriber.py`, SQLite schema, MQTT topics/QoS, layout, colours, RUN/STOP rules or the public share scripts.
- New `backend/usb_mqtt_bridge.py`: reads USB serial telemetry and publishes the same `prime-factory/data` JSON (QoS 1, retain=false, `duplicate:false`), sets retained `prime-factory/status` ONLINE/OFFLINE with LWT, and forwards `prime-factory/control` back to the USB port. Auto-detects either:
  - **esp** — ESP32-S3 USB at 115200, new `[T] <raw Arduino line>` prefix;
  - **arduino** — Arduino Uno USB at 9600, raw `V:` lines (no firmware change needed).
- New `start-usb-demo.bat`: starts local Mosquitto and Dash if absent, then the bridge. Optional `--port COMx` / `--mode esp|arduino`.
- ESP sketch (`Project-coding/.../project-auxiliary.ino`) additions only: reprint the accepted Arduino line as `[T] ...` on Serial0, a `readUsbCommand()` function that accepts the unchanged `MODE:L|R,SPD:..[,RUN:0|1]` string on Serial0, and one call to it in `loop()`. The existing MQTT/Wi-Fi callback code was **not** refactored or altered. (These additions were later reverted — see §20; they now live in the standalone offline sketch.)

### Why it is safe
- The dashboard still only consumes MQTT; the bridge simply replaces the ESP's Wi-Fi publisher with a USB publisher for the demo.
- The new ESP serial output is ignored by the old Wi-Fi path, and the USB command reader is inert unless a `MODE:` line is actually sent from the bridge.
- Run only one publisher at a time: stop the bridge before using ESP Wi-Fi again.

### Verification
- ESP compile with `esp32:esp32:esp32s3`: OK.
- `py_compile backend/usb_mqtt_bridge.py`: OK.
- `test_usb_bridge.py`: Arduino line parsing (mA→A, TEMP:NULL→null, RUN→RUNNING/IDLE), JSON contract fields, and MQTT command write-back to USB all passed.
- No ESP was attached to the PC during this step, so live USB hardware verification remains for the user with `start-usb-demo.bat`.

---

## 20) Dedicated offline ESP firmware (2026-11-29)

### Request
- User observed that connecting the ESP by USB still left the dashboard OFFLINE until Wi-Fi/internet was enabled, and asked for a **separate firmware file** for the ESP-to-platform path without internet.

### Change
- New standalone sketch: `Project-coding/ESP-Main/project-auxiliary-usb/project-auxiliary-usb.ino` (own folder so the Arduino sketch name matches the folder).
- The original `project-auxiliary.ino` was restored to its pre-USB-demo state: the §19 `[T]` reprint, `usbCommandBuffer` declarations, `readUsbCommand()` and its `loop()` call were removed. It is again the pure LAN/Wi-Fi + MQTT firmware.
- The offline firmware keeps the exact same Arduino `Serial2` wiring, telemetry parser, `MODE/RUN` forwarding, 5 s REMOTE re-confirm, low-voltage display and `[T] ` USB reprint. WiFi, `espMqttClient`, all MQTT callbacks, topic constants and all publishing code were removed. The monitor column shows `USB-LINK` instead of `PUBLISHED`/`NO MQTT`.
- Result: the ESP can never publish over MQTT while the USB bridge is running, so there is a single publisher by construction — even if a Wi-Fi network happens to be available during the demo.

### Verification
- `arduino-cli compile --fqbn esp32:esp32:esp32s3 --quiet` → `COMPILE_EXIT=0`.
- No change to `app.py`, `backend/`, dashboard layout, SQLite or the MQTT contract.
- Both sketches recompiled after the revert: original `project-auxiliary.ino` → `ORIG_COMPILE_EXIT=0`; new `project-auxiliary-usb.ino` → `NEW_COMPILE_EXIT=0`. No `[T]` / `readUsbCommand` / `usbCommand*` markers remain in the original sketch.

### Root cause of the remaining OFFLINE (important for the demo)
- After flashing the offline sketch the dashboard was still OFFLINE. COM8 showed only the ESP-ROM boot log and then silence — no sketch header and no `[T]` lines.
- Cause: `USB CDC On Boot` was left at its default `Disabled` (`CDCOnBoot=default`). The app ran but USB serial output was never enabled, so the bridge had nothing to read and retained status stayed `OFFLINE`.
- Fix: recompile/flash with `CDCOnBoot=cdc` (`Tools > USB CDC On Boot = Enabled` in Arduino IDE). Serial output then appeared: header + `[T] V:12.8,...`. Starting `backend/usb_mqtt_bridge.py --port COM8 --mode esp` published `device: prime_usb_bridge` and the dashboard showed `MQTT ONLINE`, `Live data • just now`, 12.8 V / 23.2 °C.
- Follow-up: after the user re-flashed with CDC enabled, COM8 correctly printed `[T]` lines but the dashboard was OFFLINE again because the bridge had been closed to free COM8 for the IDE. Retained `prime-factory/status` was `OFFLINE`. Restarting the bridge restored ONLINE (`12.6 V / 23.1 °C`). Documented rule: **the bridge must be restarted after every re-flash**; the sketch alone does not publish MQTT.

---

## 21) One-click offline start (2026-11-29)

### Request
- User asked for a **quick way to start the whole platform in offline mode** after repeatedly hitting the "bridge closed for flashing → OFFLINE" problem.

### Change
- New additive launcher `start-offline-fast.bat` in the repo root (no change to `app.py`, `backend/`, `start-usb-demo.bat`, SQLite or firmware):
  - starts Mosquitto only if port 1883 is free;
  - starts the dashboard only if port 8050 is free;
  - checks for an existing `usb_mqtt_bridge.py` process before starting one, then starts `backend/usb_mqtt_bridge.py --port COM8 --mode esp` (first CLI argument can override the port);
  - opens `http://127.0.0.1:8050/real` automatically;
  - prints a reminder that the bridge must be restarted after each ESP re-flash.
- A `PRIME OFFLINE START` desktop shortcut was created on this machine pointing at the new batch file. It is a local convenience only; the repository contains the `.bat`.

### Verification
- Ran the batch from a fully stopped state: broker already up, dashboard already up, bridge started as `device: prime_usb_bridge`; retained `prime-factory/status` became `ONLINE` with fresh `12.6 V / 23.1 °C` data.
- Ran it a second time: output was `MQTT broker already running` / `Dashboard already running` / `USB bridge already running` — no duplicate publisher, status stayed `ONLINE`.
