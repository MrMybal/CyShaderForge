param(
    [string]$Configuration = 'Release',
    [string]$CyMCPSDKRoot = '',
    [string]$CurlRoot = '',
    [switch]$CodeMode = $true,
    [switch]$Insight,
    [string]$QuickJSSource = '',
    [string]$CyInsightSource = '',
    [string]$BuildDirectory = '',
    [switch]$GatewayTests
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path "$PSScriptRoot/../..").Path
$cmakePath = (Get-Command cmake -ErrorAction SilentlyContinue).Source
if (-not $cmakePath) {
    $cmakePath = "${env:ProgramFiles}/Microsoft Visual Studio/2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe"
}
$options = @()
$options += "-DCYMCP_BUILD_CODE_MODE=$($CodeMode.IsPresent.ToString().ToUpperInvariant())"
$options += "-DCYMCP_ENABLE_INSIGHT=$($Insight.IsPresent.ToString().ToUpperInvariant())"
$options += "-DCYSF_BUILD_GATEWAY_TESTS=$($GatewayTests.IsPresent.ToString().ToUpperInvariant())"
if ($QuickJSSource) { $options += "-DCYMCP_QUICKJS_SOURCE_DIR=$QuickJSSource" }
if ($CyInsightSource) { $options += "-DFETCHCONTENT_SOURCE_DIR_CYINSIGHTLIB=$CyInsightSource" }
if ($CyMCPSDKRoot) { $options += "-DCYSF_CYMCP_SOURCE_DIR=$CyMCPSDKRoot" }
if ($CurlRoot) { $options += "-DCURL_ROOT=$CurlRoot" }
if (-not $BuildDirectory) { $BuildDirectory = "$projectRoot/runtime/build" }
& $cmakePath -S $projectRoot -B $BuildDirectory -G 'Visual Studio 17 2022' -A x64 @options
if ($LASTEXITCODE) { throw 'CMake configure failed' }
& $cmakePath --build $BuildDirectory --config $Configuration --parallel
if ($LASTEXITCODE) { throw 'Native build failed' }
if ($BuildDirectory -eq "$projectRoot/runtime/build") {
    Copy-Item -LiteralPath "$BuildDirectory/$Configuration/CyShaderForge.exe" -Destination "$projectRoot/CyShaderForge.exe"
}
