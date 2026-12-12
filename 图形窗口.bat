@echo off
rem ============================================================
rem  IMPORTANT: this file must stay GBK / cp936 encoded.
rem ============================================================
chcp 936 >nul 2>nul
setlocal
cd /d "%~dp0"
title 超星学习通 图形版

set "PY="
if exist "D:\python3.14.7\python.exe" set "PY=D:\python3.14.7\python.exe"
if not defined PY for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%P"
if not defined PY goto :nopython

"%PY%" -c "import tkinter" >nul 2>nul
if errorlevel 1 goto :notk

"%PY%" -c "import numpy,requests,Crypto,bs4,fontTools,PIL,cv2,ddddocr" >nul 2>nul
if not errorlevel 1 (
    echo   首次运行，正在安装依赖（走清华镜像，约 1 分钟）...
    "%PY%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
    if errorlevel 1 goto :pipfail
)

for %%i in ("%PY%") do set "PYDIR=%%~dpi"
set "PYW=%PY%"
if exist "%PYDIR%pythonw.exe" set "PYW=%PYDIR%pythonw.exe"
start "" "%PYW%" "%~dp0gui.py"
goto :done

:nopython
echo   [错误] 没有找到可用的 Python 3。
pause
goto :done

:notk
echo   [错误] 缺少 Tkinter，请重装 Python 并勾选 tcl/tk and IDLE。
pause
goto :done

:pipfail
echo   [错误] 依赖安装失败，请检查网络。
pause

:done
endlocal
exit /b 0
