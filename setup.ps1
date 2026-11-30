param([switch]$ForceConfig)

# Reproducible local setup for DWSIM 10.2.14 and the upstream MCP server.
# No administrator rights, machine PATH edits, registry edits or global packages.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$projectRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$downloadRoot = Join-Path $projectRoot 'downloads'
$runtimeRoot = Join-Path $projectRoot 'runtime'
$buildRoot = Join-Path $projectRoot '.build'
$dwsimRoot = Join-Path $runtimeRoot 'dwsim'
$dotnetRoot = Join-Path $runtimeRoot 'dotnet'
$vendorRoot = Join-Path $projectRoot 'vendor/dwsim_mcp'
$sourceRoot = Join-Path $vendorRoot 'src'
foreach ($directory in @($downloadRoot, $runtimeRoot, $buildRoot)) {
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
}
if (![Environment]::Is64BitProcess) {
    throw 'Run this script in 64-bit Windows PowerShell on an Intel or AMD Windows PC.'
}
if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
    throw 'This package is pinned to Windows x64. Use an Intel or AMD Windows PC for this guide.'
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'

function Assert-ProjectPath([string]$Path) {
    $absolute = [IO.Path]::GetFullPath($Path)
    $prefix = $projectRoot.TrimEnd('\') + '\'
    if (!$absolute.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw ('Path is outside the project: ' + $absolute)
    }
    return $absolute
}

function Get-VerifiedArchive([string]$Url, [string]$Name, [string]$Algorithm, [string]$ExpectedHash) {
    $archive = Assert-ProjectPath (Join-Path $downloadRoot $Name)
    if (Test-Path -LiteralPath $archive -PathType Leaf) {
        $actual = (Get-FileHash -LiteralPath $archive -Algorithm $Algorithm).Hash
        if ($actual -eq $ExpectedHash) {
            Write-Host ('Using verified download: ' + $Name)
            return $archive
        }
        throw ('Checksum mismatch in ' + $archive + '. Move this file out of downloads and rerun setup. It has not been used.')
    }
    $partial = Assert-ProjectPath ($archive + '.partial')
    Write-Host ('Downloading ' + $Name + ' ...')
    Invoke-WebRequest -Uri $Url -OutFile $partial -UseBasicParsing -TimeoutSec 900
    $actual = (Get-FileHash -LiteralPath $partial -Algorithm $Algorithm).Hash
    if ($actual -ne $ExpectedHash) {
        throw ('Downloaded checksum mismatch for ' + $Name + '. The .partial file was retained for inspection. Do not use it.')
    }
    Move-Item -LiteralPath $partial -Destination $archive
    return $archive
}

function Expand-VerifiedArchive([string]$Archive, [string]$Destination, [string]$ExpectedHash, [string]$RequiredFile) {
    $destinationPath = Assert-ProjectPath $Destination
    $marker = Join-Path $destinationPath '.verified-archive.sha'
    if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        ((Get-Content -Raw -LiteralPath $marker).Trim() -eq $ExpectedHash) -and
        (Test-Path -LiteralPath (Join-Path $destinationPath $RequiredFile) -PathType Leaf)) {
        Write-Host ('Using extracted runtime: ' + $destinationPath)
        return
    }
    New-Item -ItemType Directory -Path $destinationPath -Force | Out-Null
    Write-Host ('Extracting to ' + $destinationPath + ' ...')
    Expand-Archive -LiteralPath $Archive -DestinationPath $destinationPath -Force
    if (!(Test-Path -LiteralPath (Join-Path $destinationPath $RequiredFile) -PathType Leaf)) {
        throw ('The archive did not contain ' + $RequiredFile)
    }
    Set-Content -LiteralPath $marker -Value $ExpectedHash -Encoding ascii
}

$dwsimHash = 'EC907567795B22050D79516AA4F0A6B81665C1C32B044F7CDA0A8DB27578279B'
$sdkHash = '7A114C318FA7F1D9822991B534B2814D0E78386CEDA816B371F5141ACEFE741D87CCB606EDE06CADAC8F9AC5070E32B708A67BBD1619FF5E5A7858A27874EF48'
$dwsimArchive = Get-VerifiedArchive 'https://github.com/DanWBR/dwsim10/releases/download/v10.2.14/dwsim-10.2.14-win-x64.zip' 'dwsim-10.2.14-win-x64.zip' 'SHA256' $dwsimHash
$sdkArchive = Get-VerifiedArchive 'https://builds.dotnet.microsoft.com/dotnet/Sdk/10.0.403/dotnet-sdk-10.0.403-win-x64.zip' 'dotnet-sdk-10.0.403-win-x64.zip' 'SHA512' $sdkHash
Expand-VerifiedArchive $dwsimArchive $dwsimRoot $dwsimHash 'DWSIM.UI.Desktop.Avalonia.exe'
Expand-VerifiedArchive $sdkArchive $dotnetRoot $sdkHash 'dotnet.exe'

# Verify the bundled upstream source before compiling it.
$manifestPath = Join-Path $vendorRoot 'source_manifest.json'
if (!(Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw 'Missing vendor source manifest.' }
$manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
foreach ($entry in $manifest.files) {
    $sourceFile = Join-Path $vendorRoot $entry.path
    if (!(Test-Path -LiteralPath $sourceFile -PathType Leaf)) { throw ('Missing upstream source: ' + $entry.path) }
    if ((Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256).Hash -ne $entry.sha256) {
        throw ('Bundled upstream source changed: ' + $entry.path + '. Restore the original vendor folder before running this setup.')
    }
}
$dotnetExe = Join-Path $dotnetRoot 'dotnet.exe'
$compiler = Join-Path $dotnetRoot 'sdk/10.0.403/Roslyn/bincore/csc.dll'
$referenceDirectory = Join-Path $dotnetRoot 'packs/Microsoft.NETCore.App.Ref/10.0.14/ref/net10.0'
if (!(Test-Path -LiteralPath $compiler -PathType Leaf) -or !(Test-Path -LiteralPath $referenceDirectory -PathType Container)) {
    throw 'The extracted SDK does not contain the expected compiler and .NET 10 reference assemblies.'
}
$outputDll = Join-Path $dwsimRoot 'dwsim-mcp.dll'
$responseFile = Join-Path $buildRoot 'compile_mcp.rsp'
$arguments = @('/nostdlib+', '/target:exe', '/langversion:latest', '/nullable:disable', ('/out:"' + $outputDll + '"'))
$references = @(Get-ChildItem (Join-Path $referenceDirectory '*.dll'))
$references += @(Get-ChildItem (Join-Path $dwsimRoot '*.dll') | Where-Object {
    ($_.Name -like 'DWSIM*' -and $_.Name -ne 'dwsim-mcp.dll') -or
    $_.Name -in @('Newtonsoft.Json.dll', 'SkiaSharp.dll', 'CapeOpen.dll', 'ICSharpCode.SharpZipLib.dll')
})
$arguments += @($references | ForEach-Object { '/reference:"' + $_.FullName + '"' })
$arguments += @(Get-ChildItem $sourceRoot -Recurse -Filter '*.cs' | ForEach-Object { '"' + $_.FullName + '"' })
$arguments | Set-Content -LiteralPath $responseFile -Encoding utf8
Write-Host 'Compiling the pinned upstream DWSIM MCP server ...'
& $dotnetExe $compiler /noconfig ('@' + $responseFile)
if ($LASTEXITCODE -ne 0) { throw ('MCP compilation failed with exit code ' + $LASTEXITCODE) }
Copy-Item -LiteralPath (Join-Path $dwsimRoot 'DWSIM.UI.Desktop.Avalonia.deps.json') -Destination (Join-Path $dwsimRoot 'dwsim-mcp.deps.json') -Force
$runtimeConfig = @{
    runtimeOptions = @{
        tfm = 'net10.0'
        framework = @{ name = 'Microsoft.NETCore.App'; version = '10.0.14' }
        configProperties = @{ 'System.Runtime.Serialization.EnableUnsafeBinaryFormatterSerialization' = $false }
    }
}
$runtimeConfig | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $dwsimRoot 'dwsim-mcp.runtimeconfig.json') -Encoding utf8

$configPath = Join-Path $projectRoot 'config.json'
if (!(Test-Path -LiteralPath $configPath -PathType Leaf) -or $ForceConfig) {
    $config = @{
        ollama_url = 'http://127.0.0.1:11434'
        model = 'qwen3.5:4b'
        mcp_command = @($dotnetExe, $outputDll, '--stdio')
        mcp_cwd = $dwsimRoot
        dwsim_exe = (Join-Path $dwsimRoot 'DWSIM.UI.Desktop.Avalonia.exe')
        auto_open_flowsheet = $true
        dwsim_version = '10.2.14'
        solver_timeout_s = 60
        rpc_timeout_s = 120
        llm_timeout_s = 180
    }
    $config | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $configPath -Encoding utf8
    Write-Host 'Wrote config.json for this project location.'
} else {
    Write-Host 'Kept existing config.json. Use -ForceConfig only after moving the project or deliberately resetting its paths.'
}
Write-Host 'DWSIM and MCP setup complete. Continue with the Python and Ollama steps in the guide.'
