Set-StrictMode -Version Latest

function Invoke-Checked {
    param([Parameter(Mandatory)][string]$FilePath, [string[]]$NativeArguments = @())
    & $FilePath @NativeArguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $FilePath"
    }
}

function Find-InnoCompiler {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, (Join-Path $env:LOCALAPPDATA 'Programs'))) {
        if (-not $base) { continue }
        foreach ($version in @('7', '6')) {
            $candidate = Join-Path $base "Inno Setup $version\ISCC.exe"
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
    throw 'Install Inno Setup 6.3+ on the build machine, or add ISCC.exe to PATH.'
}

function Find-WindowsSignTool {
    $command = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $kits = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' -ErrorAction SilentlyContinue
    if ($kits -and $kits.KitsRoot10) {
        $candidate = Get-ChildItem (Join-Path $kits.KitsRoot10 'bin\*\x64\signtool.exe') -ErrorAction SilentlyContinue |
            Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
        if ($candidate) { return $candidate.FullName }
    }
    throw 'Code signing requires signtool.exe from the Windows SDK on the build machine.'
}

function Get-SigningCertificate {
    param([Parameter(Mandatory)][string]$Thumbprint)
    $Thumbprint = $Thumbprint.Replace(' ', '')
    if ($Thumbprint -notmatch '^[a-fA-F0-9]{40}$') { throw 'Invalid signing certificate thumbprint.' }
    $certificate = Get-Item "Cert:\CurrentUser\My\$Thumbprint" -ErrorAction Stop
    if (-not $certificate.HasPrivateKey) { throw 'The signing certificate has no accessible private key.' }
    if ($certificate.NotAfter -le (Get-Date) -or $certificate.NotBefore -gt (Get-Date)) {
        throw 'The signing certificate is not currently valid.'
    }
    $usage = $certificate.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.37' }
    if (-not $usage -or -not (@($usage.EnhancedKeyUsages | ForEach-Object { $_.Value }) -contains '1.3.6.1.5.5.7.3.3')) {
        throw 'The certificate does not permit code signing.'
    }
    return $certificate
}

function Get-BundleCodeFiles {
    param([Parameter(Mandatory)][string]$BundlePath)
    return @(Get-ChildItem -LiteralPath $BundlePath -Recurse -File |
        Where-Object { $_.Extension.ToLowerInvariant() -in @('.exe', '.dll', '.pyd') } |
        Sort-Object FullName)
}

function Sign-Bundle {
    param([string]$BundlePath, [string]$SignTool, [string]$Thumbprint, [string]$TimestampUrl)
    foreach ($file in (Get-BundleCodeFiles -BundlePath $BundlePath)) {
        $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
        if ($signature.Status -eq 'Valid') { continue }
        if ($signature.Status -ne 'NotSigned') {
            throw "Existing signature is invalid or untrusted: $($file.FullName) ($($signature.Status))"
        }
        Invoke-Checked -FilePath $SignTool -NativeArguments @(
            'sign', '/sha1', $Thumbprint, '/s', 'My', '/fd', 'SHA256',
            '/tr', $TimestampUrl, '/td', 'SHA256', '/d', 'Weaselware', $file.FullName
        )
    }
}

function Write-SignatureReport {
    param([string]$BundlePath, [string]$OutputPath, [switch]$RequireTrusted)
    $root = (Get-Item -LiteralPath $BundlePath).FullName.TrimEnd('\')
    $rows = @(foreach ($file in (Get-BundleCodeFiles -BundlePath $root)) {
        $signature = Get-AuthenticodeSignature -LiteralPath $file.FullName
        [pscustomobject]@{
            path = $file.FullName.Substring($root.Length + 1)
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            signature = [string]$signature.Status
            signer = if ($signature.SignerCertificate) { $signature.SignerCertificate.Subject } else { $null }
        }
    })
    if (-not $rows.Count) { throw 'No native code was found in the application bundle.' }
    $untrusted = @($rows | Where-Object { $_.signature -ne 'Valid' })
    [ordered]@{
        application = 'Weaselware'
        all_native_code_trusted = ($untrusted.Count -eq 0)
        native_file_count = $rows.Count
        files = $rows
    } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $OutputPath -Encoding UTF8
    if ($RequireTrusted -and $untrusted.Count) {
        throw "$($untrusted.Count) native files lack a valid trusted signature. See $OutputPath"
    }
}
