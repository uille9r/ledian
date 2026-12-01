@echo off
rem ledian worker: run collection and 48h tracking only, without opening an HTTP port.
rem Set LEDIAN_DB to the same database the web service uses.
setlocal
cd /d "%~dp0.."
if not defined LEDIAN_DB set LEDIAN_DB=data\ledian.sqlite3
if not defined LEDIAN_HOT_API set LEDIAN_HOT_API=http://127.0.0.1:6688
if not defined LEDIAN_INTERVAL set LEDIAN_INTERVAL=600
python -m ledian --worker --interval %LEDIAN_INTERVAL% --db "%LEDIAN_DB%" --hot-api "%LEDIAN_HOT_API%"
