@echo off
rem start_cdp_chrome.bat - launch a headed Chrome with CDP port for Pinduoduo login/query.
rem Usage: run it in an interactive desktop (e.g. WorkBuddy computer-use virtual desktop via open_app),
rem or double-click it on your own desktop. Profile and logs live under %USERPROFILE%\.pdd-logistics
setlocal
if "%PDD_CDP_PORT%"=="" set "PDD_CDP_PORT=9444"
if "%PDD_PROFILE%"=="" set "PDD_PROFILE=%USERPROFILE%\.pdd-logistics\profile_xdesk"
if not exist "%PDD_PROFILE%" mkdir "%PDD_PROFILE%"

set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" (
  echo [pdd] Chrome not found, install Google Chrome first.
  exit /b 1
)

start "" "%CHROME%" --remote-debugging-port=%PDD_CDP_PORT% --user-data-dir="%PDD_PROFILE%" --no-first-run --no-default-browser-check --disable-session-crashed-bubble --window-size=470,900 --window-position=20,5 --lang=zh-CN about:blank
endlocal
