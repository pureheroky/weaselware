param(
    [switch]$Installer,
    [switch]$AllowUnsigned,
    [string]$PythonExe,
    [string]$CertificateThumbprint = $env:WEASELWARE_SIGN_CERT_THUMBPRINT,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-common.ps1')
Set-Location (Join-Path $PSScriptRoot '..')
if ($env:OS -ne 'Windows_NT') {
    throw 'Build the Windows executable on Windows 10/11.'
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv is required. Install it with: winget install --id astral-sh.uv -e'
}
if (-not $PythonExe) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        throw 'Install Python 3.13 from python.org: winget install --id Python.Python.3.13 -e --source winget'
    }
    $pythonOutput = & py -V:PythonCore/3.13 -I -c 'import sys, ctypes, unicodedata; print(sys.executable)'
    if ($LASTEXITCODE -ne 0 -or -not $pythonOutput) {
        throw 'PythonCore 3.13 could not load. Check the Python installation and the Application Control message.'
    }
    $PythonExe = ([string]$pythonOutput).Trim()
}
$PythonExe = (Get-Item -LiteralPath $PythonExe).FullName
Invoke-Checked -FilePath $PythonExe -NativeArguments @('-I', '-c', 'import sys, ctypes, unicodedata; assert sys.version_info[:2] == (3, 13)')
$env:UV_PYTHON = $PythonExe
$env:UV_PYTHON_PREFERENCE = 'only-system'
$env:UV_PYTHON_DOWNLOADS = 'never'
# Use one source of truth for Python preference; uv treats its alias flags as conflicting.
Remove-Item Env:UV_MANAGED_PYTHON, Env:UV_NO_MANAGED_PYTHON -ErrorAction SilentlyContinue
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:LOCALAPPDATA 'Weaselware\.venv-psf313'
if (-not (Test-Path (Join-Path $env:UV_PROJECT_ENVIRONMENT 'pyvenv.cfg'))) {
    Invoke-Checked -FilePath $PythonExe -NativeArguments @('-m', 'venv', $env:UV_PROJECT_ENVIRONMENT)
}
if ($Installer -and -not $CertificateThumbprint -and -not $AllowUnsigned) {
    throw 'A public installer requires a signing certificate. Use -AllowUnsigned only for a test build.'
}
$compiler = if ($Installer) { Find-InnoCompiler } else { $null }
$signTool = $null
if ($CertificateThumbprint) {
    $certificate = Get-SigningCertificate -Thumbprint $CertificateThumbprint
    $CertificateThumbprint = $certificate.Thumbprint
    $signTool = Find-WindowsSignTool
    if ($TimestampUrl -notmatch '^https?://[A-Za-z0-9./:_-]+$') { throw 'Invalid timestamp service URL.' }
}
Invoke-Checked -FilePath uv -NativeArguments @('sync', '--locked', '--group', 'dev', '--python', $PythonExe)
Invoke-Checked -FilePath uv -NativeArguments @('run', '--no-sync', 'python', 'scripts/make_icon.py')
Invoke-Checked -FilePath uv -NativeArguments @('run', '--no-sync', 'python', 'scripts/package_metadata.py')
& (Join-Path $PSScriptRoot 'build-hardware.ps1')
Invoke-Checked -FilePath uv -NativeArguments @(
    'run', '--no-sync', 'pyinstaller', '--noconfirm', '--clean', '--windowed', '--onedir', '--noupx',
    '--name', 'Weaselware', '--paths', 'src', '--icon', 'src/weaselware/assets/weaselware.ico',
    '--manifest', 'build/windows.manifest', '--version-file', 'build/version_info.txt',
    '--collect-submodules', 'weaselware', '--collect-data', 'weaselware',
    '--copy-metadata', 'psutil', '--copy-metadata', 'PySide6',
    '--copy-metadata', 'PySide6_Essentials', '--copy-metadata', 'shiboken6',
    '--exclude-module', 'tkinter', '--exclude-module', 'PySide6.QtWebEngineCore',
    '--exclude-module', 'PySide6.QtWebEngineWidgets', 'run.py'
)
$root = (Get-Location).Path
$bundle = Join-Path $root 'dist\Weaselware'
Copy-Item -LiteralPath (Join-Path $root 'build\hardware') -Destination (Join-Path $bundle 'hardware') -Recurse -Force
Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination $bundle
Copy-Item -LiteralPath (Join-Path $root 'THIRD-PARTY-NOTICES.txt') -Destination $bundle
Invoke-Checked -FilePath uv -NativeArguments @(
    'run', '--no-sync', 'python', 'scripts/check_windows_bundle.py', $bundle,
    '--output', (Join-Path $root 'build\bundle-check.json')
)
$release = Join-Path $root 'dist\release'
New-Item -ItemType Directory -Force -Path $release | Out-Null
$data = Get-Content -LiteralPath (Join-Path $root 'build\package.json') -Raw | ConvertFrom-Json
if ($signTool) {
    Sign-Bundle -BundlePath $bundle -SignTool $signTool -Thumbprint $CertificateThumbprint -TimestampUrl $TimestampUrl
}
$report = Join-Path $release 'native-signatures.json'
Write-SignatureReport -BundlePath $bundle -OutputPath $report -RequireTrusted:([bool]$signTool)
& (Join-Path $PSScriptRoot 'test-windows-package.ps1') -AppExe (Join-Path $bundle 'Weaselware.exe') `
    -ScreenshotPath (Join-Path $root 'build\frozen-smoke.png')
if ($Installer) {
    $parameters = @(
        "/DAppVersion=$($data.version)", "/DBundleDir=$bundle", "/DBuildDir=$(Join-Path $root 'build')",
        "/DReleaseDir=$release", "/DSignedBuild=$([int][bool]$signTool)"
    )
    if ($signTool) {
        New-Item -ItemType Directory -Force -Path (Join-Path $root 'build\signed-uninstallers') | Out-Null
        # Inno signs setup, uninstall and temporary installer copies through this tool.
        $signCommand = 'WeaselwareSign=$q{0}$q sign /sha1 {1} /s My /fd SHA256 /tr $q{2}$q /td SHA256 /d Weaselware $f' -f `
            $signTool, $CertificateThumbprint, $TimestampUrl
        $parameters += "/S$signCommand"
    }
    $parameters += (Join-Path $root 'packaging\Weaselware.iss')
    Invoke-Checked -FilePath $compiler -NativeArguments $parameters
    $suffix = if ($signTool) { '' } else { '-unsigned' }
    $setup = Join-Path $release "Weaselware-$($data.version)-windows-x64-Setup$suffix.exe"
    if (-not (Test-Path -LiteralPath $setup)) { throw 'Installer output was not created.' }
    if ($signTool) {
        Invoke-Checked -FilePath $signTool -NativeArguments @('verify', '/pa', '/all', $setup)
    }
    $hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $([IO.Path]::GetFileName($setup))" | Set-Content (Join-Path $release 'SHA256SUMS.txt') -Encoding ASCII
    Write-Host "Installer ready: $setup"
    if (-not $signTool) { Write-Warning 'This is an unsigned test installer. Windows may block it.' }
}
Write-Host "Application bundle: $bundle"
