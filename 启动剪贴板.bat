@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 局域网剪贴板
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "clipboard.py"
) else (
  python "clipboard.py"
)
pause
