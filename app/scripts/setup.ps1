param([switch]$SkipBuild, [string]$CyMCPSDKRoot = '', [string]$CurlRoot = '')
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path "$PSScriptRoot/../..").Path
Set-Location -LiteralPath $projectRoot
& "$PSScriptRoot/setup-vulkan.ps1"
$cyui = (Get-Content -LiteralPath "$projectRoot/app/dependencies.lock.json" -Raw | ConvertFrom-Json).CyUI
$target = Join-Path $projectRoot 'external/CyUI'
$gitCheckout = @('-c', "safe.directory=$($target.Replace('\','/'))", '-C', $target)
$existing = Test-Path -LiteralPath "$target/.git"
if (-not $existing) {
    git clone --no-checkout $cyui.url $target
    if ($LASTEXITCODE) { throw 'CyUI download failed' }
}
$current = git @gitCheckout rev-parse HEAD
if ($LASTEXITCODE) { throw 'Cannot read the CyUI checkout revision' }
if (-not $existing -or $current -ne $cyui.commit) {
    if ($existing) {
        $link = (Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint
        if ($link -or -not (Test-Path -LiteralPath "$target/.git" -PathType Container)) {
            throw 'Use a separate clone of the locked CyUI revision at external/CyUI to preserve the shared checkout.'
        }
        $changes = @(git @gitCheckout status --porcelain)
        if ($LASTEXITCODE) { throw 'Cannot read the CyUI checkout status' }
        if ($changes.Count) { throw 'CyUI has local changes. Preserve them before switching to the locked revision.' }
    }
    git @gitCheckout cat-file -e "$($cyui.commit)^{commit}" 2>$null
    if ($LASTEXITCODE) {
        git @gitCheckout fetch --no-tags $cyui.url $cyui.commit
        if ($LASTEXITCODE) { throw 'Cannot fetch the locked CyUI revision' }
    }
    git @gitCheckout checkout --detach $cyui.commit
    if ($LASTEXITCODE) { throw 'Pinned CyUI checkout failed' }
}
if (-not (Test-Path -LiteralPath "$projectRoot/external/json/json.hpp")) {
    New-Item -ItemType Directory -Path "$projectRoot/external/json" -Force | Out-Null
    Invoke-WebRequest https://raw.githubusercontent.com/nlohmann/json/v3.11.3/single_include/nlohmann/json.hpp -OutFile "$projectRoot/external/json/json.hpp"
    Invoke-WebRequest https://raw.githubusercontent.com/nlohmann/json/v3.11.3/LICENSE.MIT -OutFile "$projectRoot/external/json/LICENSE.MIT"
}
$jsonHash=(Get-FileHash -LiteralPath "$projectRoot/external/json/json.hpp" -Algorithm SHA256).Hash
if ($jsonHash -ne '9BEA4C8066EF4A1C206B2BE5A36302F8926F7FDC6087AF5D20B417D0CF103EA6') { throw 'JSON header checksum mismatch' }
if (-not (Test-Path -LiteralPath "$projectRoot/runtime/python/Scripts/python.exe")) {
    python -m venv "$projectRoot/runtime/python"
    if ($LASTEXITCODE) { throw 'Python 3.11+ is required' }
}
$pythonPath = "$projectRoot/runtime/python/Scripts/python.exe"
& $pythonPath -m pip install --keyring-provider disabled -r "$projectRoot/app/requirements.lock.txt"
if ($LASTEXITCODE) { throw 'Runtime installation failed' }
& $pythonPath -m pip install --keyring-provider disabled --no-deps -e "$projectRoot/external/CyUI" -e $projectRoot
if ($LASTEXITCODE) { throw 'Package installation failed' }
$cyuiVersion = & $pythonPath -B -c 'from cyui_modules import __version__; print(__version__)'
if ($LASTEXITCODE -or $cyuiVersion -ne $cyui.version) { throw "Expected CyUI $($cyui.version), loaded '$cyuiVersion'" }
if (-not $SkipBuild) { & "$PSScriptRoot/build.ps1" -CyMCPSDKRoot $CyMCPSDKRoot -CurlRoot $CurlRoot }
& $pythonPath "$PSScriptRoot/make_demo.py"
& $pythonPath "$PSScriptRoot/make_resource_demo.py"
& $pythonPath "$PSScriptRoot/make_graphics_demo.py"
& $pythonPath "$PSScriptRoot/make_raster_state_demo.py"
& $pythonPath "$PSScriptRoot/make_mesh_demo.py"
& $pythonPath "$PSScriptRoot/make_compile_demo.py"
& $pythonPath "$PSScriptRoot/make_advanced_demo.py"
& $pythonPath "$PSScriptRoot/make_ray_pipeline_demo.py"
& $pythonPath "$PSScriptRoot/make_ray_scene_demo.py"
& $pythonPath "$PSScriptRoot/collect_licenses.py"
& $pythonPath -m pytest -q -m 'not gpu and not unreal' "$projectRoot/app/tests"
if ($LASTEXITCODE) { throw 'Runtime verification failed' }
