param(
    [Parameter(Mandatory)][string]$InstallerPath,
    [Parameter(Mandatory)][string]$OutputPath,
    [switch]$RequireTrusted,
    [int]$TimeoutSeconds = 120
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-common.ps1')
$InstallerPath = (Get-Item -LiteralPath $InstallerPath).FullName
if ($RequireTrusted -and (Get-AuthenticodeSignature -LiteralPath $InstallerPath).Status -ne 'Valid') {
    throw 'The installer has no valid trusted signature.'
}
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
New-Item -ItemType Directory -Force -Path $OutputPath | Out-Null
# Keep the script ASCII-compatible with Windows PowerShell 5.1 while testing Unicode paths.
$folderName = 'Weaselware install test {0} {1}{2} {3}' -f ([char]0x03A9), ([char]0x7528), ([char]0x6237), [guid]::NewGuid().ToString('N')
$testParent = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$installRoot = Join-Path $testParent $folderName
if (Test-Path -LiteralPath $installRoot) { throw 'The installer test requires a fresh destination.' }
# The install directory is isolated, but Inno's per-user registration and shortcuts are shared.
# Refuse to touch an existing installation when this test is run outside a fresh CI machine.
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Weaselware.Monitor_is1'
if (Test-Path -LiteralPath $uninstallKey) {
    throw 'Run this installer test in a clean VM or CI runner; Weaselware is already installed.'
}
foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('DesktopDirectory'))) {
    if (Test-Path -LiteralPath (Join-Path $folder 'Weaselware.lnk')) {
        throw 'Run this installer test in a clean VM or CI runner; a Weaselware shortcut already exists.'
    }
}

function Invoke-InstallerProcess {
    param([string]$Executable, [string]$NativeArguments)
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $Executable
    $start.UseShellExecute = $false
    $start.Arguments = $NativeArguments
    $process = [Diagnostics.Process]::Start($start)
    if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
        $process.Kill()
        throw 'Installer operation timed out.'
    }
    if ($process.ExitCode -ne 0) { throw "Installer operation failed: $($process.ExitCode)" }
}

try {
    $log = Join-Path $OutputPath 'install.log'
    Invoke-InstallerProcess -Executable $InstallerPath -NativeArguments `
        ('/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /DIR="{0}" /LOG="{1}"' -f $installRoot, $log)
    $executable = Join-Path $installRoot 'Weaselware.exe'
    if (-not (Test-Path -LiteralPath $executable)) { throw 'The installer did not deploy Weaselware.exe.' }
    foreach ($notice in @('LICENSE', 'THIRD-PARTY-NOTICES.txt')) {
        if (-not (Test-Path -LiteralPath (Join-Path $installRoot $notice))) {
            throw "The installer did not deploy $notice."
        }
    }
    $registration = Get-ItemProperty -LiteralPath $uninstallKey -ErrorAction Stop
    if ($registration.InstallLocation.TrimEnd('\') -ne $installRoot.TrimEnd('\')) {
        throw 'The uninstaller registration does not point to the test installation.'
    }
    # WScript.Shell reads shortcut targets through a legacy ANSI API and loses
    # characters outside the system code page. Windows Shell preserves Unicode.
    $shell = New-Object -ComObject Shell.Application
    $shortcutNumber = 0
    foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('DesktopDirectory'))) {
        $shortcut = Join-Path $folder 'Weaselware.lnk'
        if (-not (Test-Path -LiteralPath $shortcut)) { throw "Missing application shortcut: $shortcut" }
        $item = $shell.NameSpace($folder).ParseName('Weaselware.lnk')
        if (-not $item -or -not $item.IsLink) { throw "Windows Shell cannot read the shortcut: $shortcut" }
        $link = $item.GetLink
        $target = [string]$link.Path
        $shortcutNumber++
        [ordered]@{
            shortcut = $shortcut
            target = $target
            expected_target = $executable
            working_directory = [string]$link.WorkingDirectory
            arguments = [string]$link.Arguments
        } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $OutputPath "shortcut-$shortcutNumber.json") -Encoding UTF8
        if ($target -ne $executable) {
            throw "Incorrect shortcut target: $shortcut. Expected '$executable'; found '$target'."
        }
    }
    Write-SignatureReport -BundlePath $installRoot -OutputPath (Join-Path $OutputPath 'installed-signatures.json') -RequireTrusted:$RequireTrusted
    & (Join-Path $PSScriptRoot 'test-windows-package.ps1') -AppExe $executable -ScreenshotPath (Join-Path $OutputPath 'installed-app.png')
} finally {
    $uninstaller = Join-Path $installRoot 'unins000.exe'
    if (Test-Path -LiteralPath $uninstaller) {
        $log = Join-Path $OutputPath 'uninstall.log'
        Invoke-InstallerProcess -Executable $uninstaller -NativeArguments `
            ('/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="{0}"' -f $log)
    }
}
if (Test-Path -LiteralPath (Join-Path $installRoot 'Weaselware.exe')) { throw 'Uninstall left the executable installed.' }
if (Test-Path -LiteralPath $uninstallKey) { throw 'Uninstall left the test application registered.' }
foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('DesktopDirectory'))) {
    if (Test-Path -LiteralPath (Join-Path $folder 'Weaselware.lnk')) { throw 'Uninstall left a test shortcut.' }
}
Write-Host 'Installer deployed the app and shortcuts, the installed app launched, and uninstall completed.'
