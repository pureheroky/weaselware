# Windows build-machine step. Recipients do not need a .NET SDK or a separate sensor app.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows-common.ps1')
$root = Split-Path $PSScriptRoot -Parent
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
    throw 'The Windows build machine needs the .NET SDK: winget install --id Microsoft.DotNet.SDK.10 -e'
}
$project = Join-Path $root 'native\Weaselware.Sensors\Weaselware.Sensors.csproj'
$output = Join-Path $root 'build\hardware'
$packages = Join-Path $root 'build\nuget'
if (Test-Path -LiteralPath $output) { Remove-Item -LiteralPath $output -Recurse -Force }
Invoke-Checked -FilePath dotnet -NativeArguments @('restore', $project, '--packages', $packages, '--use-lock-file')
Invoke-Checked -FilePath dotnet -NativeArguments @('build', $project, '--no-restore', '-c', 'Release', '-o', $output)
$helper = Join-Path $output 'Weaselware.Sensors.exe'
$result = & $helper --self-test
if ($LASTEXITCODE -ne 0) { throw 'Sensor helper self-test failed.' }
$data = $result | ConvertFrom-Json
if ($data.protocol -ne 1) { throw 'Sensor helper returned the wrong protocol version.' }
$licenses = Join-Path $output 'licenses'
New-Item -ItemType Directory -Force -Path $licenses | Out-Null
Copy-Item (Join-Path $root 'native\Weaselware.Sensors\THIRD-PARTY-NOTICES.txt') $licenses
Copy-Item (Join-Path $root 'native\Weaselware.Sensors\packages.lock.json') (Join-Path $licenses 'native-packages.lock.json')
# Preserve metadata and any included license files for transitive packages.
foreach ($file in (Get-ChildItem -LiteralPath $packages -Recurse -File | Where-Object {
    $_.Extension -eq '.nuspec' -or $_.Name -match '^(LICENSE|COPYING|NOTICE|THIRD-PARTY)'
})) {
    $relative = $file.FullName.Substring($packages.Length + 1)
    $target = Join-Path $licenses $relative
    New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $target
}
Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/LibreHardwareMonitor/LibreHardwareMonitor/v0.9.6/LICENSE' -OutFile (Join-Path $licenses 'LibreHardwareMonitor-LICENSE.txt')
Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/archive/refs/tags/v0.9.6.zip' -OutFile (Join-Path $licenses 'LibreHardwareMonitor-0.9.6-source.zip')
Write-Host "Sensor helper built and checked: $helper"
