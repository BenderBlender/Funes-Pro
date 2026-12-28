@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

set "INSTALLER=%~dp0install_project.py"
set "PYEXE=C:\Python310\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

if not "%~1"=="" (
    if "%~2"=="" (
        set "PROJ=%~1"
        goto :run_default
    )
    "%PYEXE%" -B -X utf8 "%INSTALLER%" %*
    set "RC=%ERRORLEVEL%"
    echo.
    pause
    exit /b %RC%
)

echo === Funes-Pro: автономная установка памяти строго в проект ===
set /p "PROJ=Путь к папке проекта (можно перетащить сюда): "
if not defined PROJ exit /b 0
set "PROJ=!PROJ:"=!"

:run_default
set "PROJ=!PROJ:"=!"
set "TEMP=!PROJ!\work\funes\tmp"
set "TMP=!PROJ!\work\funes\tmp"
set "TMPDIR=!PROJ!\work\funes\tmp"
if not exist "!TEMP!" mkdir "!TEMP!"

"%PYEXE%" -B -X utf8 "%INSTALLER%" --project-dir "!PROJ!"
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
