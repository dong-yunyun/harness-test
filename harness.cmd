@echo off
rem 入口启动器（IF-048）：设置 PYTHONPATH 后执行 python -m chat_harness，并透传进程退出码。
setlocal
set "PYTHONPATH=%~dp0src"
python -m chat_harness %*
exit /b %ERRORLEVEL%
