@echo off
title PRIME-Factory Share Link
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0share-link.ps1" %*
echo.
echo   Default link gives FULL CONTROL to anyone who has the URL.
echo   Use: start-share-link.bat -ReadOnly   for monitoring-only sharing.
echo   Use: start-share-link.bat -Stop       to stop the tunnel.
echo.
echo   You can close this window anytime.
pause
