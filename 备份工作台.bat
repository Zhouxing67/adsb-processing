@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" >nul || exit /b 1
if not exist ".venv\Scripts\adsb.exe" (
    echo 未找到工作台环境，请先在项目根目录执行 uv sync。
    popd
    pause
    exit /b 1
)
".venv\Scripts\adsb.exe" backup create
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" echo 备份失败，请检查上方提示。
popd
pause
exit /b %RESULT%
