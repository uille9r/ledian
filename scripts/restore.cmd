@echo off
rem 用法：scripts\restore.cmd data\backups\ledian-20261201-120000.sqlite3
cd /d "%~dp0.."
if "%~1"=="" (
  echo 用法：scripts\restore.cmd ^<备份文件^>
  exit /b 2
)
if not defined LEDIAN_DB set LEDIAN_DB=data\ledian.sqlite3
python -m ledian.ops --db "%LEDIAN_DB%" restore "%~1"
