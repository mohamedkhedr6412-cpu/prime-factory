@echo off
setlocal
set "PROJECT=%~dp0"
set "PY=%PROJECT%venv\Scripts\python.exe"
set "MOSQ=C:\prime-factory\mosquitto\mosquitto.exe"
set "MOSQ_CONF=C:\prime-factory\mosquitto\mosquitto_prime.conf"
set "PORT=COM8"
if not "%~1"=="" set "PORT=%~1"

echo ============================================================
echo  PRIME-Factory - FAST OFFLINE START (no WiFi / no internet)
echo  ESP sketch: project-auxiliary-usb.ino  (USB CDC On Boot = Enabled)
echo ============================================================
echo.

if not exist "%PY%" (
  echo [ERROR] venv not found: %PY%
  pause
  exit /b 1
)

rem ---- 1) Local MQTT broker ----
netstat -ano | findstr ":1883 " >nul
if errorlevel 1 (
  if exist "%MOSQ%" (
    echo [1/3] Starting MQTT broker...
    start "PRIME Mosquitto" /min "%MOSQ%" -c "%MOSQ_CONF%"
    timeout /t 2 >nul
  ) else (
    echo [ERROR] Mosquitto not found: %MOSQ%
    pause
    exit /b 1
  )
) else (
  echo [1/3] MQTT broker already running.
)

rem ---- 2) Dashboard ----
netstat -ano | findstr ":8050 " >nul
if errorlevel 1 (
  echo [2/3] Starting dashboard...
  start "PRIME Dashboard" /min /D "%PROJECT%" "%PY%" app.py
  timeout /t 3 >nul
) else (
  echo [2/3] Dashboard already running.
)

rem ---- 3) USB bridge (single publisher) ----
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*usb_mqtt_bridge.py*' }) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
  echo [3/3] USB bridge already running.
) else (
  echo [3/3] Starting USB bridge on %PORT% ...
  start "PRIME USB Bridge" /D "%PROJECT%" "%PY%" backend\usb_mqtt_bridge.py --port %PORT% --mode esp
)

echo.
echo Opening http://127.0.0.1:8050/real
echo Keep the "PRIME USB Bridge" window open during the demo.
echo After any ESP re-flash, run this file again (it restarts the bridge).
echo.
start "" "http://127.0.0.1:8050/real"
timeout /t 5 >nul
