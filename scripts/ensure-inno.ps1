# Build-machine helper; never runs on an end user's computer.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-common.ps1')
try {
    $compiler = Find-InnoCompiler
    $version = (Get-Item -LiteralPath $compiler).VersionInfo
    if ($version.FileMajorPart -gt 6 -or ($version.FileMajorPart -eq 6 -and $version.FileMinorPart -ge 3)) {
        Write-Host "Using Inno Setup: $compiler"
        return
    }
} catch {
    Write-Host 'Preparing Inno Setup on the Windows build machine.'
}
$temporary = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$installer = Join-Path $temporary 'innosetup-6.7.4.exe'
$url = 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe'
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $installer
$signature = Get-AuthenticodeSignature -LiteralPath $installer
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notlike '*Pyrsys B.V.*') {
    throw 'The downloaded Inno Setup compiler installer has an unexpected signature.'
}
$process = Start-Process -FilePath $installer -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', '/CURRENTUSER') -PassThru -Wait
if ($process.ExitCode -ne 0) { throw "Inno Setup installation failed: $($process.ExitCode)" }
$compiler = Find-InnoCompiler
Write-Host "Inno Setup ready: $compiler"
