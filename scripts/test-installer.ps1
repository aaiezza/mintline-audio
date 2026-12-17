$ErrorActionPreference = 'Stop'
$installer = (Get-ChildItem "$PSScriptRoot\..\dist\installer\*-setup.exe").FullName
$account = "$env:USERDOMAIN\$env:USERNAME"
$parameters = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/ACCOUNT=$account", '/HOSTIP=192.168.50.20')
$marker = Join-Path $env:LOCALAPPDATA '.mintline-audio\installer-preservation-test'
New-Item -ItemType Directory -Force -Path (Split-Path $marker) | Out-Null
Set-Content $marker 'Preserve user state on uninstall'
$process = Start-Process -FilePath $installer -ArgumentList $parameters -Wait -PassThru
if ($process.ExitCode -ne 0) { throw "Installer failed: $($process.ExitCode)" }
try {
  Start-Sleep -Seconds 7 # Exercise at least two supervisor ticks, not just SCM registration.
  $service = Get-CimInstance Win32_Service -Filter "Name='MintlineAudio'"
  if ($service.StartMode -ne 'Auto' -or $service.State -ne 'Running') { throw 'Service is not automatic and running' }
  if (-not $service.DelayedAutoStart) { throw 'Service does not use delayed automatic startup' }
  if ($service.StartName -ne 'LocalSystem') { throw 'Supervisor has the wrong account' }
  $config = Get-ItemProperty 'HKLM:\SOFTWARE\MintlineAudio'
  $expectedSid = ([System.Security.Principal.WindowsIdentity]::GetCurrent()).User.Value
  if ($config.OwnerSid -ne $expectedSid) { throw 'Incorrect authorized user SID' }
  $exe = "$env:ProgramFiles\Mintline Audio\mintline-audio.exe"
  $noticesDirectory = "$env:ProgramFiles\Mintline Audio\Third-party notices"
  foreach ($notice in 'Components.txt', 'CPython.txt', 'PortAudio.txt', 'PyWinRT.txt', 'OpenSSL.txt') {
    if (-not (Test-Path (Join-Path $noticesDirectory $notice))) { throw "Missing installed notice $notice" }
  }
  if (-not (Test-Path "$env:ProgramFiles\Mintline Audio\LICENSE")) { throw 'Project license was not installed' }
  $launcher = "$env:ProgramFiles\Mintline Audio\start-mintline-audio.exe"
  $startShortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Mintline Audio\Start Mintline Audio.lnk'
  if (-not (Test-Path $startShortcut)) { throw 'Start Mintline Audio shortcut was not installed' }
  $certShortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Mintline Audio\Find Mintline Audio iPhone Certificate.lnk'
  if (-not (Test-Path $certShortcut)) { throw 'Find iPhone Certificate shortcut was not installed' }
  $shell = New-Object -ComObject WScript.Shell
  if ($shell.CreateShortcut($certShortcut).Arguments -ne '--locate-certificate') { throw 'Find iPhone Certificate shortcut uses the wrong command' }
  if ($shell.CreateShortcut($startShortcut).TargetPath -ne $launcher) { throw 'Start shortcut targets the wrong executable' }
  $keyApp = "$env:ProgramFiles\Mintline Audio\mintline-audio-pairing-keys.exe"
  $keyShortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Mintline Audio\Mintline Audio Pairing Keys.lnk'
  if (-not (Test-Path $keyShortcut)) { throw 'Pairing Keys shortcut was not installed' }
  if ($shell.CreateShortcut($keyShortcut).TargetPath -ne $keyApp) { throw 'Pairing Keys shortcut targets the wrong executable' }
  $keyCheck = Start-Process -FilePath $keyApp -ArgumentList '--check' -PassThru
  if (-not $keyCheck.WaitForExit(30000)) {
    Stop-Process -Id $keyCheck.Id -Force
    throw 'Pairing Keys did not exit'
  }
  if ($keyCheck.ExitCode -ne 0) { throw 'Frozen Pairing Keys could not load Tk or use Windows key protection' }
  $keyDirectory = Join-Path $env:RUNNER_TEMP "mintline-audio-pairing-fixture-$PID"
  $env:INTERCOM_PAIRING_FIXTURE = $keyDirectory
  @'
import os
from pathlib import Path
from audio_bridge.config import atomic_json, new_config
from audio_bridge.pairing import protect_key
from audio_bridge.service import settings

installed = settings()
config, _ = new_config(installed["HostName"], installed["Port"], installed["HostIp"])
config["dns_names"] = [installed["HostDns"]] if installed["HostDns"] else []
protect_key(config, "fake-key-for-Windows-installer-smoke-test")
atomic_json(Path(os.environ["INTERCOM_PAIRING_FIXTURE"]) / "config.json", config)
'@ | python -
  if ($LASTEXITCODE -ne 0) { throw 'Could not write protected pairing-key fixture' }
  $capturedKey = & $exe --directory $keyDirectory installer-pairing-key
  if ($LASTEXITCODE -ne 0 -or $capturedKey -cne 'fake-key-for-Windows-installer-smoke-test') {
    throw 'Setup could not retrieve the protected pairing key'
  }
  & $exe --directory $keyDirectory installer-pairing-key --copy
  if ($LASTEXITCODE -ne 0) { throw 'Setup could not copy the protected pairing key' }
  @'
import win32clipboard

win32clipboard.OpenClipboard()
try:
    key = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
finally:
    win32clipboard.CloseClipboard()
raise SystemExit(0 if key == "fake-key-for-Windows-installer-smoke-test" else 1)
'@ | python -
  if ($LASTEXITCODE -ne 0) { throw 'Setup copied a different pairing key' }
  @'
import os
import subprocess
from pathlib import Path

from audio_bridge.locking import HostLock

directory = Path(os.environ["INTERCOM_PAIRING_FIXTURE"])
exe = Path(os.environ["ProgramFiles"]) / "Mintline Audio" / "mintline-audio.exe"
with HostLock(directory):
    result = subprocess.run(
        [exe, "--directory", directory, "configure"],
        input="\n", text=True, capture_output=True, timeout=25, check=True,
    )
assert "Host URL: https://" in result.stdout
'@ | python -
  if ($LASTEXITCODE -ne 0) { throw 'Configure could not show the URL while the host lock was held' }
  Remove-Item $keyDirectory -Recurse -Force
  & $exe --help
  if ($LASTEXITCODE -ne 0) { throw 'Frozen executable does not start' }
  & $exe runtime-check
  if ($LASTEXITCODE -ne 0) { throw 'Frozen audio dependencies or notification icon failed' }
  & $exe service-control stop
  if ($LASTEXITCODE -ne 0) { throw 'Cannot stop service' }
  foreach ($attempt in 1..2) {
    $launch = Start-Process -FilePath $launcher -PassThru
    if (-not $launch.WaitForExit(40000)) {
      Stop-Process -Id $launch.Id -Force
      throw 'Start Mintline Audio did not exit'
    }
    if ($launch.ExitCode -ne 0 -or (Get-Service MintlineAudio).Status -ne 'Running') {
      throw "Start Mintline Audio failed on attempt $attempt"
    }
  }
  # Syntax-check the user-facing source wrapper without executing a download/install.
  $parseErrors = $null
  $tokens = $null
  [System.Management.Automation.Language.Parser]::ParseFile(
    "$PSScriptRoot\setup-windows.ps1", [ref]$tokens, [ref]$parseErrors) | Out-Null
  if ($parseErrors.Count -ne 0) { throw "PowerShell parse errors: $parseErrors" }
  # Leave an independent installed process holding packaged files during uninstall.
  # The demo uses no real devices and is bound to loopback.
  $demoDirectory = Join-Path $env:RUNNER_TEMP "mintline-audio-uninstall-demo-$PID"
  $demo = Start-Process -FilePath $exe -ArgumentList "--directory `"$demoDirectory`" demo --port 18080" -WindowStyle Hidden -PassThru
  $packageVersion = python -c "from importlib.metadata import version; print(version('mintline-audio'))"
  if ($LASTEXITCODE -ne 0 -or -not $packageVersion) { throw 'Could not determine the source package version' }
  $ready = $false
  foreach ($attempt in 1..20) {
    if ($demo.HasExited) { throw 'Installed demo exited before uninstall test' }
    try {
      $response = Invoke-RestMethod 'http://127.0.0.1:18080/api/servers' -TimeoutSec 1
      if ($response.simulated -and $response.app_version -eq $packageVersion) { $ready = $true; break }
    } catch {
      Start-Sleep -Milliseconds 250
    }
  }
  if (-not $ready) { throw 'Installed demo did not start before uninstall test' }
  foreach ($asset in Get-ChildItem "$PSScriptRoot\..\audio_bridge\web" -File) {
    $path = if ($asset.Name -eq 'index.html') { '/' } else { "/$($asset.Name)" }
    $servedAsset = Join-Path $demoDirectory $asset.Name
    Invoke-WebRequest "http://127.0.0.1:18080$path" -TimeoutSec 3 -OutFile $servedAsset
    if ((Get-FileHash $servedAsset).Hash -ne (Get-FileHash $asset.FullName).Hash) {
      throw "Installed host served a different version of $($asset.Name)"
    }
  }
} finally {
  $uninstaller = "$env:ProgramFiles\Mintline Audio\unins000.exe"
  $removed = Start-Process -FilePath $uninstaller -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
  if ($removed.ExitCode -ne 0) { throw 'Uninstaller failed' }
}
if ($demo -and -not $demo.HasExited) { throw 'Uninstall left the installed program running' }
if (Get-Service MintlineAudio -ErrorAction SilentlyContinue) { throw 'Service left behind' }
if (Test-Path 'HKLM:\SOFTWARE\MintlineAudio') { throw 'Service configuration left behind' }
if (Get-NetFirewallRule -DisplayName 'Mintline Audio HTTPS', 'Mintline Audio discovery' -ErrorAction SilentlyContinue) { throw 'Firewall rules left behind' }
if (-not (Test-Path $marker)) { throw 'Uninstall removed retained user state' }
Remove-Item $marker
if (Test-Path "$env:ProgramFiles\Mintline Audio\mintline-audio.exe") { throw 'Program left behind' }
if (Test-Path $launcher) { throw 'Start Mintline Audio executable left behind' }
if (Test-Path $startShortcut) { throw 'Start Mintline Audio shortcut left behind' }
if (Test-Path $keyApp) { throw 'Pairing Keys executable left behind' }
if (Test-Path $keyShortcut) { throw 'Pairing Keys shortcut left behind' }
if (Test-Path $certShortcut) { throw 'Find iPhone Certificate shortcut left behind' }
if (Test-Path "$env:ProgramFiles\Mintline Audio\_internal\win32\servicemanager.pyd") { throw 'Service extension left behind' }
Write-Host 'Installer/service/uninstaller smoke test passed.'
