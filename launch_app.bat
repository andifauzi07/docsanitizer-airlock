@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   DocSanitizer Airlock - Managerial Data ^& Decision Airlock
echo ============================================================
echo Menyiapkan dan membuka aplikasi lokal di browser...
echo (Pada pembukaan pertama, komponen akan dipasang otomatis)
echo (Jangan tutup jendela ini selama aplikasi digunakan)
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch.py %*
    if errorlevel 1 goto :err
    goto :end
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 launch.py %*
    if errorlevel 1 goto :err
    goto :end
)

where python >nul 2>nul
if %errorlevel%==0 (
    python launch.py %*
    if errorlevel 1 goto :err
    goto :end
)

echo [ERROR] Python 3.11+ tidak ditemukan di komputer ini.
echo Silakan unduh dan pasang Python dari https://www.python.org/downloads/
echo (Pastikan mencentang "Add Python to PATH" saat instalasi).
pause
goto :end

:err
echo.
echo [PERHATIAN] Aplikasi berhenti dengan pesan kesalahan di atas.
pause

:end
endlocal
