@echo off
chcp 65001 >nul
title MailHub login
echo MailHub: %~1
"%~dp0.venv\Scripts\python.exe" -X utf8 -m mailhub login %1
pause
