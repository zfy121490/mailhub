# MailHub: install or update. Usage: right-click > Run with PowerShell, or: .\install.ps1 [-Demo] [-NoClients]
param([switch]$Demo, [switch]$NoClients)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function Run { & $args[0] @($args | Select-Object -Skip 1); if ($LASTEXITCODE) { throw "Failed: $args" } }
$py = '.\.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Run py -3.13 -m venv .venv }
Run $py -m pip install --disable-pip-version-check -q -r requirements.lock
Run $py -m pip install --disable-pip-version-check -q --no-deps -e .
if ($Demo) { Run $py -X utf8 scripts\demo_account.py }
Run $py -X utf8 -m mailhub background install
if (-not $NoClients) { Run $py -X utf8 -m mailhub clients install }
Write-Host "Done. Restart Claude Desktop and Codex, then open setup.cmd to add mail accounts."
