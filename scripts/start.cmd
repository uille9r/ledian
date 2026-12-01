@echo off
rem ledian 局域网服务：双击或由任务计划程序调用
setlocal
cd /d "%~dp0.."
if not defined LEDIAN_INVITE_CODE (
  echo 请先设置邀请码：set LEDIAN_INVITE_CODE=你的邀请码（8-128 字符）
  exit /b 2
)
set LEDIAN_HOST=0.0.0.0
if not defined LEDIAN_PORT set LEDIAN_PORT=3000
if not defined LEDIAN_DB set LEDIAN_DB=data\ledian.sqlite3
if not defined LEDIAN_HOT_API set LEDIAN_HOT_API=http://127.0.0.1:6688
python -m ledian --migrate || exit /b 1
python -m ledian --host %LEDIAN_HOST% --port %LEDIAN_PORT% --db "%LEDIAN_DB%" --hot-api "%LEDIAN_HOT_API%"
