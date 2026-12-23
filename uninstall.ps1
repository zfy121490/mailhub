# Removes the client entries. Mail accounts, credentials and drafts stay unless -Data is given.
param([switch]$Data)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$py = '.\.venv\Scripts\python.exe'
& $py -X utf8 -m mailhub clients remove
if ($LASTEXITCODE) { throw 'Could not remove the client entries' }
if ($Data) {
    if ((Read-Host 'Delete all MailHub drafts, records and saved credentials on this computer? Type DELETE') -ceq 'DELETE') {
        & $py -X utf8 scripts\wipe.py
    }
}
Write-Host 'Done. You can now delete this folder.'
