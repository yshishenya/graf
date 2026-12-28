[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Package smoke tests require Windows.' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
$testDirectory = Join-Path ([IO.Path]::GetTempPath()) ('graf-package-smoke-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($testDirectory) | Out-Null
$testPackage = Join-Path $testDirectory 'fixture.msix'
$installedExe = Join-Path $testDirectory 'GrafWindowsApp.exe'
$fixtureBytes = [byte[]](1, 2, 3, 4)
$archive = [IO.Compression.ZipFile]::Open($testPackage, [IO.Compression.ZipArchiveMode]::Create)
try {
    $writer = New-Object IO.StreamWriter($archive.CreateEntry('AppxManifest.xml').Open())
    try {
        $writer.Write(@'
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
  <Identity Name="com.graf.desktop" Publisher="CN=GRAF" Version="0.1.0.0" ProcessorArchitecture="x64" />
  <Resources><Resource Language="ru-RU" /></Resources>
  <Applications><Application Executable="GrafWindowsApp.exe" /></Applications>
  <Capabilities><Capability Name="internetClient" /><Capability Name="microphone" /><Capability Name="runFullTrust" /></Capabilities>
</Package>
'@)
    } finally { $writer.Dispose() }
    $entry = $archive.CreateEntry('GrafWindowsApp.exe').Open()
    try { $entry.Write($fixtureBytes, 0, $fixtureBytes.Length) } finally { $entry.Dispose() }
} finally { $archive.Dispose() }

# Simulate only the OS signature result. The real validator still opens and
# checks the fixture archive. This is not a signed-package or clean-image test.
function Get-AuthenticodeSignature {
    param([string]$LiteralPath)
    if ($LiteralPath -ne $testPackage) { throw 'Unexpected signature target in test.' }
    return $testSignatureResult
}

try {
    $cases = @(
        @{ Status = 'Valid'; Certificate = $true; Pass = $true },
        @{ Status = 'NotTrusted'; Certificate = $true; Pass = $false },
        @{ Status = 'HashMismatch'; Certificate = $true; Pass = $false },
        @{ Status = 'UnknownError'; Certificate = $true; Pass = $false },
        @{ Status = 'NotSigned'; Certificate = $false; Pass = $false },
        @{ Status = 'Valid'; Certificate = $false; Pass = $false }
    )
    foreach ($case in $cases) {
        $testSignatureResult = [pscustomobject]@{
            Status = $case.Status
            SignerCertificate = if ($case.Certificate) { [pscustomobject]@{ Subject = 'CN=GRAF' } } else { $null }
        }
        $passed = $true
        $failure = ''
        try { & (Join-Path $PSScriptRoot 'validate-package-smoke.ps1') -Package $testPackage | Out-Null }
        catch { $passed = $false; $failure = $_.Exception.Message }
        if ($passed -ne $case.Pass) { throw "Incorrect signature gate: status=$($case.Status), certificate=$($case.Certificate), accepted=$passed; $failure" }
    }
    Write-Output "Package signature gate tests: $($cases.Count)/$($cases.Count) PASS (simulated OS results)."
    $testSignatureResult = [pscustomobject]@{
        Status = 'Valid'
        SignerCertificate = [pscustomobject]@{ Subject = 'CN=GRAF' }
    }
    & {
        function Get-AppxPackage {
            param([string]$Name, [string]$PackageTypeFilter)
            if ($Name -cne 'com.graf.desktop' -or $PackageTypeFilter -ne 'Main') { throw 'Unexpected registration query.' }
            return [pscustomobject]@{
                Name = 'com.graf.desktop'
                Publisher = 'CN=GRAF'
                Version = '0.1.0.0'
                Architecture = 'X64'
                ResourceId = ''
                IsDevelopmentMode = $fixtureDevelopmentMode
                Status = 'Ok'
                PackageFullName = 'com.graf.desktop_0.1.0.0_x64__fixture'
                InstallLocation = $testDirectory
            }
        }
        $validator = Join-Path $PSScriptRoot 'validate-package-smoke.ps1'
        $fixtureDevelopmentMode = $false
        [IO.File]::WriteAllBytes($installedExe, $fixtureBytes)
        $packageSha = (Get-FileHash -LiteralPath $testPackage).Hash
        $receipt = & $validator -Package $testPackage -ExpectedPackageSha256 $packageSha -VerifyInstalled |
            Select-Object -Last 1 | ConvertFrom-Json
        if ($receipt.running_window -ne 'not_checked' -or $receipt.version -ne '0.1.0.0' -or
            $receipt.installed_executable_sha256 -ine (Get-FileHash -LiteralPath $installedExe).Hash) {
            throw 'Exact installed check produced an incorrect receipt.'
        }
        $fixtureDevelopmentMode = $true
        $failure = ''
        try { & $validator -Package $testPackage -ExpectedPackageSha256 $packageSha -VerifyInstalled | Out-Null }
        catch { $failure = $_.Exception.Message }
        if ($failure -cne 'Installed GRAF registration does not match the verified MSIX.') {
            throw 'A loose registration was not rejected.'
        }
        $fixtureDevelopmentMode = $false
        [IO.File]::WriteAllBytes($installedExe, [byte[]](1, 2, 3, 5))
        $failure = ''
        try { & $validator -Package $testPackage -ExpectedPackageSha256 $packageSha -VerifyInstalled | Out-Null }
        catch { $failure = $_.Exception.Message }
        if ($failure -cne 'Installed GRAF executable does not match the MSIX payload.') {
            throw 'A changed installed executable was not rejected.'
        }
    }
    Write-Output 'Exact installed package tests: 3/3 PASS (simulated registration and signature).'
    # A native COM host must not ship the C#/WinRT projection, even when the
    # archive has a trusted signature. Test root and nested/case variants.
    $projectionPaths = @('Microsoft.Web.WebView2.Core.Projection.dll', 'nested/MICROSOFT.WEB.WEBVIEW2.CORE.PROJECTION.DLL')
    foreach ($projectionPath in $projectionPaths) {
        $archive = [IO.Compression.ZipFile]::Open($testPackage, [IO.Compression.ZipArchiveMode]::Update)
        try { $archive.CreateEntry($projectionPath) | Out-Null } finally { $archive.Dispose() }
        $failure = ''
        try { & (Join-Path $PSScriptRoot 'validate-package-smoke.ps1') -Package $testPackage | Out-Null }
        catch { $failure = $_.Exception.Message }
        if ($failure -notlike 'Native package contains a managed WebView2 projection:*') {
            throw "Managed WebView2 projection was not rejected: $projectionPath"
        }
        $archive = [IO.Compression.ZipFile]::Open($testPackage, [IO.Compression.ZipArchiveMode]::Update)
        try { $archive.GetEntry($projectionPath).Delete() } finally { $archive.Dispose() }
    }
    Write-Output "Native WebView2 payload tests: $($projectionPaths.Count)/$($projectionPaths.Count) PASS."
    $archive = [IO.Compression.ZipFile]::OpenRead($testPackage)
    try {
        $reader = New-Object IO.StreamReader($archive.GetEntry('AppxManifest.xml').Open())
        try { $fixtureManifest = $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $archive.Dispose() }
    $languageCases = @(
        @{ Resources = '<Resource Language="en-US" />'; Label = 'en-US'; Pass = $false },
        @{ Resources = '<Resource  />'; Label = 'missing'; Pass = $false },
        @{ Resources = '<Resource Language="" />'; Label = 'empty'; Pass = $false },
        @{ Resources = '<Resource Language="ru" />'; Label = 'ru'; Pass = $true },
        @{ Resources = '<Resource Language="RU-ru" />'; Label = 'RU-ru'; Pass = $true },
        @{ Resources = '<Resource Language="ru-RU" />'; Label = 'ru-RU'; Pass = $true },
        @{ Resources = '<Resource Language="ru-RU" /><Resource Language="en-US" />'; Label = 'ru-RU+en-US'; Pass = $true }
    )
    foreach ($case in $languageCases) {
        $archive = [IO.Compression.ZipFile]::Open($testPackage, [IO.Compression.ZipArchiveMode]::Update)
        try {
            $archive.GetEntry('AppxManifest.xml').Delete()
            $writer = New-Object IO.StreamWriter($archive.CreateEntry('AppxManifest.xml').Open())
            try { $writer.Write($fixtureManifest.Replace('<Resource Language="ru-RU" />', $case.Resources)) }
            finally { $writer.Dispose() }
        } finally { $archive.Dispose() }
        $passed = $true
        try { & (Join-Path $PSScriptRoot 'validate-package-smoke.ps1') -Package $testPackage | Out-Null }
        catch { $passed = $false }
        if ($passed -ne $case.Pass) { throw "Package resource language gate failed: $($case.Label)" }
    }
    Write-Output "Package resource language tests: $($languageCases.Count)/$($languageCases.Count) PASS."

    # Store channel: the package uploaded to Partner Center carries the issued
    # identity, declares x64 and has no tester signature (Microsoft signs it).
    $testerIdentity = 'Name="com.graf.desktop" Publisher="CN=GRAF"'
    $storeIdentity = 'Name="2brain.pro.GRAF.REC" Publisher="CN=BE57B037-6793-4CC8-A7C2-83C839A8B8EA"'
    if (-not $fixtureManifest.Contains($testerIdentity)) { throw 'Store fixture: tester identity not found.' }
    $unsigned = [pscustomobject]@{ Status = 'NotSigned'; SignerCertificate = $null }
    $testerSigned = [pscustomobject]@{ Status = 'Valid'; SignerCertificate = [pscustomobject]@{ Subject = 'CN=GRAF' } }
    $storeCases = @(
        @{ Name = 'issued identity, unsigned'; Manifest = $fixtureManifest.Replace($testerIdentity, $storeIdentity); Signature = $unsigned; Channel = 'Store'; Pass = $true; Message = '' },
        @{ Name = 'tester signature'; Manifest = $fixtureManifest.Replace($testerIdentity, $storeIdentity); Signature = $testerSigned; Channel = 'Store'; Pass = $false; Message = 'Store package must not carry the tester signature.' },
        @{ Name = 'tester identity'; Manifest = $fixtureManifest; Signature = $unsigned; Channel = 'Store'; Pass = $false; Message = 'Unexpected package identity: com.graf.desktop' },
        @{ Name = 'foreign publisher'; Manifest = $fixtureManifest.Replace($testerIdentity, 'Name="2brain.pro.GRAF.REC" Publisher="CN=OTHER"'); Signature = $unsigned; Channel = 'Store'; Pass = $false; Message = 'Unexpected package publisher: CN=OTHER' },
        @{ Name = 'foreign name'; Manifest = $fixtureManifest.Replace($testerIdentity, 'Name="other.app" Publisher="CN=BE57B037-6793-4CC8-A7C2-83C839A8B8EA"'); Signature = $unsigned; Channel = 'Store'; Pass = $false; Message = 'Unexpected package identity: other.app' },
        @{ Name = 'arm64'; Manifest = $fixtureManifest.Replace($testerIdentity, $storeIdentity).Replace('ProcessorArchitecture="x64"', 'ProcessorArchitecture="arm64"'); Signature = $unsigned; Channel = 'Store'; Pass = $false; Message = "Store package must declare x64: 'arm64'" },
        @{ Name = 'architecture missing'; Manifest = $fixtureManifest.Replace($testerIdentity, $storeIdentity).Replace(' ProcessorArchitecture="x64"', ''); Signature = $unsigned; Channel = 'Store'; Pass = $false; Message = "Store package must declare x64: ''" },
        @{ Name = 'store identity on tester channel'; Manifest = $fixtureManifest.Replace($testerIdentity, $storeIdentity); Signature = $testerSigned; Channel = 'Tester'; Pass = $false; Message = 'Unexpected package identity: 2brain.pro.GRAF.REC' }
    )
    foreach ($case in $storeCases) {
        $archive = [IO.Compression.ZipFile]::Open($testPackage, [IO.Compression.ZipArchiveMode]::Update)
        try {
            $archive.GetEntry('AppxManifest.xml').Delete()
            $writer = New-Object IO.StreamWriter($archive.CreateEntry('AppxManifest.xml').Open())
            try { $writer.Write($case.Manifest) } finally { $writer.Dispose() }
        } finally { $archive.Dispose() }
        $testSignatureResult = $case.Signature
        $passed = $true
        $failure = ''
        try { & (Join-Path $PSScriptRoot 'validate-package-smoke.ps1') -Package $testPackage -Channel $case.Channel | Out-Null }
        catch { $passed = $false; $failure = $_.Exception.Message }
        if ($passed -ne $case.Pass -or (-not $case.Pass -and $failure -cne $case.Message)) {
            throw "Store channel gate failed: $($case.Name); accepted=$passed; $failure"
        }
    }
    Write-Output "Store channel identity tests: $($storeCases.Count)/$($storeCases.Count) PASS (simulated OS results)."
} finally {
    # Only generated files and their now-empty directory are removed.
    [IO.File]::Delete($testPackage)
    [IO.File]::Delete($installedExe)
    [IO.Directory]::Delete($testDirectory)
}
