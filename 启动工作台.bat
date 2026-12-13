@echo off
setlocal
chcp 65001 >nul

set "ROOT=%~dp0"
set "ADSB_EXE=%ROOT%.venv\Scripts\adsb.exe"

if not exist "%ADSB_EXE%" (
    echo [错误] 未找到项目虚拟环境入口："%ADSB_EXE%"
    echo 请先在项目根目录执行 uv sync 完成 Python 环境初始化。
    echo.
    pause
    exit /b 1
)

pushd "%ROOT%" >nul || (
    echo [错误] 无法切换到项目目录："%ROOT%"
    echo.
    pause
    exit /b 1
)

"%ADSB_EXE%" match workbench %*
set "EXIT_CODE=%errorlevel%"
popd >nul

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [错误] 工作台未能正常启动或异常退出（退出码 %EXIT_CODE%）。
    echo 可在项目根目录运行 .venv\Scripts\adsb.exe doctor 检查运行环境。
    echo.
    pause
)

exit /b %EXIT_CODE%
