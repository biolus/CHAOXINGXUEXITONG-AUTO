@echo off
rem ============================================================
rem  IMPORTANT: this file must stay GBK / cp936 encoded.
rem  cmd.exe loses byte-sync on UTF-8 .bat files that contain
rem  Chinese text, which splits lines and throws fake errors.
rem ============================================================
chcp 936 >nul 2>nul
setlocal
cd /d "%~dp0"
title 超星学习通 自动刷课

rem ---------- 1. locate python ----------
set "PY="
if exist "D:\python3.14.7\python.exe" set "PY=D:\python3.14.7\python.exe"
if not defined PY for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%P"
if not defined PY for /f "delims=" %%P in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%P"
if not defined PY goto :nopython

rem ---------- 2. dependency self-check ----------
"%PY%" -c "import numpy,requests,Crypto,bs4,fontTools,PIL,cv2,ddddocr" >nul 2>nul
if not errorlevel 1 goto :ready
echo.
echo   首次运行，正在安装依赖（走清华镜像，约 1 分钟）...
echo.
"%PY%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
if errorlevel 1 goto :pipfail

:ready
rem ---------- 3. pass-through when args are given ----------
if "%~1"=="" goto :menu
chcp 65001 >nul 2>nul
"%PY%" chaoxing.py %* 2>&1 | "%PY%" tee_log.py
chcp 936 >nul 2>nul
echo.
pause
goto :done

rem ---------- 4. interactive menu ----------
:menu
cls
echo.
echo   ==========================================================
echo      超星学习通   自动刷课 / 答题 / 考试
echo   ==========================================================
echo.
echo      解释器：%PY%
echo.
echo      ※ 纯协议脚本：不开浏览器、不弹网页，所有进度
echo        直接打印在窗口里，跑完会自动存一份运行日志。
echo.
echo      [1]  查看课程列表（第一次用先跑这个，拿到课程序号）
echo      [2]  开始刷课（命令行窗口，实时滚动输出）
echo      [3]  图形窗口（推荐：输入框 + 真进度条 + 日志区）
echo      [4]  打开运行日志文件夹（排障 / 查历史）
echo      [5]  退出
echo.
echo   ==========================================================
echo.
choice /c 12345 /n /m "  请选择 1 / 2 / 3 / 4 / 5 ："
if errorlevel 5 goto :done
if errorlevel 4 goto :logs
if errorlevel 3 goto :gui
if errorlevel 2 goto :run
if errorlevel 1 goto :list

:gui
"%PY%" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto :notk
for %%i in ("%PY%") do set "PYDIR=%%~dpi"
set "PYW=%PY%"
if exist "%PYDIR%pythonw.exe" set "PYW=%PYDIR%pythonw.exe"
start "" "%PYW%" "%~dp0gui.py"
echo   图形窗口已打开（本窗口可以关掉）。
timeout /t 2 >nul
goto :done

:list
echo.
set "USER="
set /p "USER=  账号（手机号）："
if not defined USER goto :menu
set "PASS="
set /p "PASS=  密码："
if not defined PASS goto :menu
echo.
echo   正在登录并拉取课程列表...
echo.
chcp 65001 >nul 2>nul
"%PY%" chaoxing.py "%USER%" "%PASS%" ls 2>&1 | "%PY%" tee_log.py
chcp 936 >nul 2>nul
echo.
echo   课程列表输出完毕（行首序号就是刷课要填的课程序号）。
pause
goto :menu

:run
echo.
set "USER="
set /p "USER=  账号（手机号）："
if not defined USER goto :menu
set "PASS="
set /p "PASS=  密码："
if not defined PASS goto :menu
set "IDX="
set /p "IDX=  课程序号（先跑 [1] 查看）："
if not defined IDX goto :menu
echo.
echo   即将开始。注意：
echo   · 视频按 1 倍速真实时长挂机，一门课可能要挂几个小时；
echo   · 期间窗口要一直开着，最小化没事，关掉就中断；
echo   · 进度条会实时打印在下面，不会打开任何浏览器页面。
echo.
pause
echo   开始执行...
echo.
chcp 65001 >nul 2>nul
"%PY%" chaoxing.py "%USER%" "%PASS%" "%IDX%" 2>&1 | "%PY%" tee_log.py
chcp 936 >nul 2>nul
echo.
echo   本次任务结束。完整日志已存到 运行日志 文件夹。
pause
goto :menu

:logs
if exist "运行日志" (
    start "" explorer "%~dp0运行日志"
) else (
    echo.
    echo   还没有运行日志，先跑一次 [1] 或 [2]。
    pause
)
goto :menu

rem ---------- error exits ----------
:nopython
echo.
echo   [错误] 没有找到可用的 Python 3。
echo   请先安装 Python 3.12 - 3.14，安装时勾选 Add Python to PATH。
echo.
pause
goto :done

:notk
echo.
echo   [错误] 你的 Python 缺少 Tkinter 图形组件。
echo   请到 python.org 重新安装 Python，安装时勾选 tcl/tk and IDLE。
echo.
pause
goto :done

:pipfail
echo.
echo   [错误] 依赖安装失败，请检查网络后重新双击本文件。
echo.
pause

:done
endlocal
exit /b 0
