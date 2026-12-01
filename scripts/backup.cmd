@echo off
cd /d "%~dp0.."
python -m ledian.ops --db "%LEDIAN_DB%" backup
