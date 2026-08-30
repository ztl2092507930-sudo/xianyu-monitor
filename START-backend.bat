@echo off
REM ============================================================
REM  闲鱼上新监控 —— 后端一键启动脚本（Windows）
REM  双击运行即可（如果被 Windows SmartScreen 拦截，点"仍要运行"）
REM  需要：
REM    1) 已安装 Python 3.10+（建议 3.12/3.14）
REM    2) 已在本目录执行过 pip install -e backend
REM    3) 已执行 xianyu login --qrcode 扫码登录（会生成本机 cookie）
REM  启动后：
REM    本机:      http://127.0.0.1:8000/app
REM    本机备用:  http://127.0.0.1:8080/app
REM    手机/局域网:  http://<你的局域网IP>:8000/app  或  8080/app
REM    防火墙弹窗:  一定要勾"专用网络"再点"允许访问"，否则手机连不上
REM ============================================================

setlocal enabledelayedexpansion
cd /d "%~dp0"

echo [start-backend] 进入目录: %cd%

REM ----- 检查 & 停止占用 8000 / 8080 的旧进程 -----
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :8000 ^| findstr LISTENING') do (
    echo [start-backend] 清理占用 8000 的旧进程 PID=%%P
    taskkill /F /PID %%P >nul 2>&1
)
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :8080 ^| findstr LISTENING') do (
    echo [start-backend] 清理占用 8080 的旧进程 PID=%%P
    taskkill /F /PID %%P >nul 2>&1
)

REM ----- 检查依赖（没装就自动装）-----
python -c "import fastapi,uvicorn,requests,httpx,pytest" >nul 2>&1
if errorlevel 1 (
    echo [start-backend] 首次运行：正在安装依赖...
    python -m pip install --upgrade pip
    if exist backend\pyproject.toml (
        python -m pip install -e backend
    ) else (
        echo 找不到 backend\pyproject.toml，请在项目根目录下执行本脚本
        pause
        exit /b 1
    )
)

REM ----- 启动端口转发 8080 -> 8000（后台）-----
echo [start-backend] 启动 8080 -^> 8000 端口转发 (后台)...
start "xianyu-portfwd-8080" /B python backend\_portfwd_8080_to_8000.py

timeout /t 2 /nobreak >nul

REM ----- 启动后端主服务器（前台，Ctrl+C 停止）-----
echo [start-backend] 启动 FastAPI + Scanner（监听 0.0.0.0:8000）...
echo [start-backend]   本机访问:    http://127.0.0.1:8000/app
echo [start-backend]   备用 8080:   http://127.0.0.1:8080/app
echo [start-backend]   手机访问:    http://^<局域网IP^>:8000/app   或  8080/app
echo [start-backend]   停止服务:    按 Ctrl+C，或关闭本窗口
echo.
REM 若 uvicorn 默认 Scanner 源有问题，显式指定 mtop-http（默认就是）
set XIANYU_MONITOR_SOURCE=mtop-http
cd backend
python -m xianyu_monitor.app

REM ----- 退出时顺手杀掉 8080 转发 -----
cd /d "%~dp0"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr :8080 ^| findstr LISTENING') do (
    taskkill /F /PID %%P >nul 2>&1
)
endlocal
