@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" (
    echo Drop your game EXE onto this file.
    pause
    exit /b 2
)
pushd "%~dp0" || exit /b 1
"%~dp0specfloor.exe" run "%~1"
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
