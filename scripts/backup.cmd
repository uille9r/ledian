@echo off
cd /d "%~dp0.."
if not defined LEDIAN_DB set LEDIAN_DB=data\ledian.sqlite3
python -m ledian.ops --db "%LEDIAN_DB%" backup
