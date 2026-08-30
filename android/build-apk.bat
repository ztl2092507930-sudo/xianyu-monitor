@echo off
REM ===== 闲鱼监控 APK 构建脚本 (Trae sandbox 外运行) =====
set JAVA_HOME=C:\Program Files\Microsoft\jdk-17.0.20.101-hotspot
set ANDROID_HOME=%LOCALAPPDATA%\Android\Sdk
set ANDROID_SDK_ROOT=%ANDROID_HOME%
set PATH=%JAVA_HOME%\bin;%PATH%
cd /d "c:\Users\xiaozhou\Documents\trae_projects\11111\android"

echo ===== Java version =====
java -version
echo.
echo ===== Starting assembleDebug =====
call .\gradlew.bat :app:assembleDebug --no-daemon --stacktrace 1>build-log.txt 2>&1
set EXITCODE=%ERRORLEVEL%
echo.
echo ===== BUILD EXIT CODE: %EXITCODE% =====
echo EXIT_CODE=%EXITCODE% > build-exit.txt
if exist "app\build\outputs\apk\debug\app-debug.apk" (
    echo APK FOUND: app\build\outputs\apk\debug\app-debug.apk
    dir "app\build\outputs\apk\debug\app-debug.apk"
    echo APK_FOUND=true >> build-exit.txt
) else (
    echo APK NOT FOUND
    echo APK_FOUND=false >> build-exit.txt
)
echo.
echo ===== DONE. Press any key to close. =====
pause
