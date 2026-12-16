$ErrorActionPreference = 'Stop'
$executable = Join-Path $env:ProgramFiles 'Mintline Audio\mintline-audio.exe'
if (-not (Test-Path $executable)) { throw 'Install Mintline Audio using its release installer first.' }
# Starting a machine service requires an elevated PowerShell window.
& $executable service-control start
if ($LASTEXITCODE -ne 0) { throw 'Could not start Mintline Audio. Run as administrator or use Services.' }
