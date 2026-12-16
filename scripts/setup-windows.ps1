param(
  [Parameter(Mandatory=$true)][ValidatePattern('^[A-Za-z0-9-]+/[A-Za-z0-9][A-Za-z0-9._-]*$')][string]$Repository,
  [Parameter(Mandatory=$true)][string]$HostIp,
  [string]$HostDns = '',
  [string]$Name = $env:COMPUTERNAME,
  [ValidateRange(1, 65535)][int]$Port = 8443
)
$ErrorActionPreference = 'Stop'
# This wrapper installs the same permanent service as the release installer.
# Python is bundled; no activated virtualenv is needed.
$version = '1.2.0'
$asset = "mintline-audio-$version-windows-x64-setup.exe"
$release = "https://github.com/$Repository/releases/download/v$version"
$downloadDirectory = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $downloadDirectory | Out-Null
try {
  $installer = Join-Path $downloadDirectory $asset
  $manifestPath = Join-Path $downloadDirectory 'SHA256SUMS'
  Invoke-WebRequest "$release/$asset" -OutFile $installer -UseBasicParsing
  Invoke-WebRequest "$release/SHA256SUMS" -OutFile $manifestPath -UseBasicParsing
  $manifest = Get-Content $manifestPath -Raw
  $entry = @($manifest -split "`n" | Where-Object { $_.Trim().EndsWith("  $asset") })
  if ($entry.Count -ne 1) { throw 'Missing or ambiguous installer checksum.' }
  $expectedHash = ($entry[0] -split '\s+')[0]
  $actualHash = (Get-FileHash -Path $installer -Algorithm SHA256).Hash
  if ($actualHash -ine $expectedHash) { throw 'Installer checksum verification failed.' }
  foreach ($value in @($HostIp, $HostDns, $Name)) {
    if ($value -match '["\r\n]') { throw 'Host values must not contain quotes or newlines.' }
  }
  $parameters = @("/HOSTIP=`"$HostIp`"", "/HOSTDNS=`"$HostDns`"", "/HOSTNAME=`"$Name`"", "/PORT=$Port")
  $installed = Start-Process -FilePath $installer -ArgumentList $parameters -Wait -PassThru
  if ($installed.ExitCode -ne 0) { throw "Installer exited with code $($installed.ExitCode)." }
} finally {
  Remove-Item -LiteralPath $downloadDirectory -Recurse -Force
}
