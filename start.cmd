@echo off
setlocal
pushd "%~dp0backend" || exit /b 1
set "REVIEW_PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%REVIEW_PYTHON%" (
    echo Missing backend\.venv\Scripts\python.exe. Create the project environment first.
    popd
    exit /b 1
)
"%REVIEW_PYTHON%" -B -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
    echo Python 3.11 or newer is required.
    popd
    exit /b 1
)
"%REVIEW_PYTHON%" -B -m app.db.instance_lock
if errorlevel 1 (
    popd
    exit /b 1
)
set "REVIEW_PORT="
for /f "delims=" %%P in ('powershell.exe -NoProfile -Command "$ErrorActionPreference = 'Stop'; for ($reviewPort = 8000; $reviewPort -le 65535; $reviewPort++) { $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $reviewPort); try { $listener.Start(); Write-Output $reviewPort; break } catch [System.Net.Sockets.SocketException] { } finally { $listener.Stop() } }"') do set "REVIEW_PORT=%%P"
if not defined REVIEW_PORT (
    echo No available local port found.
    popd
    exit /b 1
)
echo Starting Referee Review V2 at http://127.0.0.1:%REVIEW_PORT%
echo Press Ctrl+C to stop.
start "" /b powershell.exe -NoProfile -WindowStyle Hidden -Command "for ($attempt = 0; $attempt -lt 60; $attempt++) { Start-Sleep -Milliseconds 500; try { $response = Invoke-RestMethod -Uri 'http://127.0.0.1:%REVIEW_PORT%/api/health' -TimeoutSec 1; if ($response.status -eq 'ok') { Start-Process 'http://127.0.0.1:%REVIEW_PORT%/'; break } } catch { } }"
"%REVIEW_PYTHON%" -B -m uvicorn app.main:app --host 127.0.0.1 --port %REVIEW_PORT%
set "REVIEW_EXIT=%ERRORLEVEL%"
popd
exit /b %REVIEW_EXIT%
