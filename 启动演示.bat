@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if defined VIS06_PYTHON goto selected
if exist "project\.venv\Scripts\python.exe" (
  set "VIS06_PYTHON=%CD%\project\.venv\Scripts\python.exe"
  goto selected
)
where py >nul 2>nul
if errorlevel 1 goto missing
py -3.12 -B project\demo\server.py %*
goto finished
:selected
"%VIS06_PYTHON%" -B project\demo\server.py %*
goto finished
:missing
echo 未找到 Python 3.12。请按 README 安装依赖，或设置 VIS06_PYTHON。
if "%~1"=="" pause
exit /b 2
:finished
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" exit /b 0
echo 演示未能启动。请检查终端提示和 README 的安装说明。
if "%~1"=="" pause
exit /b %RESULT%
