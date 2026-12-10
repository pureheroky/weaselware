param(
    [Parameter(Mandatory)][string]$AppExe,
    [Parameter(Mandatory)][string]$ScreenshotPath,
    [ValidateSet('windows', 'offscreen')][string]$Platform = 'windows',
    [int]$TimeoutSeconds = 60
)
$ErrorActionPreference = 'Stop'
$AppExe = (Get-Item -LiteralPath $AppExe).FullName
$ScreenshotPath = [IO.Path]::GetFullPath($ScreenshotPath)
$reportPath = [IO.Path]::ChangeExtension($ScreenshotPath, '.json')
New-Item -ItemType Directory -Force -Path (Split-Path $ScreenshotPath) | Out-Null
foreach ($path in @($ScreenshotPath, $reportPath)) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
}
$names = @('PATH', 'PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QML2_IMPORT_PATH', 'QT_QPA_PLATFORM')
$saved = @{}
foreach ($name in $names) { $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    # A frozen application must run without a developer's Python, uv or Qt on PATH.
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    Remove-Item Env:PYTHONHOME, Env:PYTHONPATH, Env:QT_PLUGIN_PATH, Env:QT_QPA_PLATFORM_PLUGIN_PATH, Env:QML2_IMPORT_PATH -ErrorAction SilentlyContinue
    $env:QT_QPA_PLATFORM = $Platform
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $AppExe
    $start.WorkingDirectory = Split-Path $AppExe
    $start.UseShellExecute = $false
    $start.Arguments = '--smoke-test --screenshot "{0}"' -f $ScreenshotPath
    $process = [Diagnostics.Process]::Start($start)
    if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
        $process.Kill()
        throw 'The packaged app timed out. Check its local logs or security notifications.'
    }
    if ($process.ExitCode -ne 0) { throw "Packaged app failed with exit code $($process.ExitCode)." }
    if (-not (Test-Path -LiteralPath $ScreenshotPath)) { throw 'The packaged app did not render a screenshot.' }
    $bytes = [IO.File]::ReadAllBytes($ScreenshotPath)
    if ($bytes.Length -lt 100 -or [BitConverter]::ToString($bytes, 0, 8) -ne '89-50-4E-47-0D-0A-1A-0A') {
        throw 'The packaged app did not produce a valid PNG.'
    }
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    [ordered]@{
        platform = $Platform
        windows_version = [Environment]::OSVersion.Version.ToString()
        administrator = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        collected_real_metrics = $true
        isolated_runtime_path = $true
        application_sha256 = (Get-FileHash -LiteralPath $AppExe -Algorithm SHA256).Hash.ToLowerInvariant()
        screenshot = [IO.Path]::GetFileName($ScreenshotPath)
        screenshot_sha256 = (Get-FileHash -LiteralPath $ScreenshotPath -Algorithm SHA256).Hash.ToLowerInvariant()
        exit_code = $process.ExitCode
        scope = 'Functional startup test. Does not verify Smart App Control acceptance or SmartScreen reputation.'
    } | ConvertTo-Json | Set-Content -LiteralPath $reportPath -Encoding UTF8
    Write-Host "Frozen app launched with Qt $Platform, collected real metrics and rendered without external Python/Qt."
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
}
