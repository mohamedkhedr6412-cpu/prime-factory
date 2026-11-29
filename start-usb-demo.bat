@echo off
setlocal
set "PROJECT=%~dp0"
set "PY=%PROJECT%venv\Scripts\python.exe"
set "MOSQ=C:\prime-factory\mosquitto\mosquitto.exe"
set "MOSQ_CONF=C:\prime-factory\mosquitto\mosquitto_prime.conf"

echo ============================================================
echo  PRIME-Factory - OFFLINE DEMO (USB, no WiFi / no internet)
echo ============================================================
echo.

if not exist "%PY%" (
  echo [ERROR] venv not found: %PY%
  pause
  exit /b 1
)

netstat -ano | findstr ":1883 " >nul
if errorlevel 1 (
  if exist "%MOSQ%" (
    echo [1/3] Starting local MQTT broker...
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

netstat -ano | findstr ":8050 " >nul
if errorlevel 1 (
  echo [2/3] Starting dashboard...
  start "PRIME Dashboard" /min /D "%PROJECT%" "%PY%" app.py
  timeout /t 3 >nul
) else (
  echo [2/3] Dashboard already running.
)

echo [3/3] Starting USB bridge (ESP ^> Arduino cable).
echo        Optional args: --port COM5  --mode esp ^| arduino
start "PRIME USB Bridge" /D "%PROJECT%" "%PY%" backend\usb_mqtt_bridge.py %*

echo.
echo Open http://127.0.0.1:8050/real in your browser.
echo Ctrl+F5 once if you had an older tab open.
echo Close the "PRIME USB Bridge" window to stop telemetry (status -^> OFFLINE).
echo.
pause
