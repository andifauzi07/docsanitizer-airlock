@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   DocSanitizer Airlock - Local Privacy Gateway
echo ==================================================
echo Membuka aplikasi lokal di browser...
echo (Jangan tutup jendela ini selama aplikasi digunakan)
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch.py
    goto :end
)

where python >nul 2>nul
if %errorlevel%==0 (
    python launch.py
    goto :end
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 launch.py
    goto :end
)

echo [ERROR] Python tidak ditemukan di perangkat ini.
echo Silakan pasang Python 3.11+ atau hubungi admin IT.
pause

:end
endlocal
