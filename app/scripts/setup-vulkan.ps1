param([switch]$SkipCompiler)
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path "$PSScriptRoot/../..").Path
$sources=@(
    @{Name='Vulkan-Headers';Repo='KhronosGroup/Vulkan-Headers';Commit='29f979ee5aa58b7b005f805ea8df7a855c39ff37'},
    @{Name='SPIRV-Reflect';Repo='KhronosGroup/SPIRV-Reflect';Commit='8542f37bd9bb202e6c49dc6a9da364c58c34d2a4'}
)
foreach ($source in $sources) {
    $target=Join-Path $projectRoot "external/$($source.Name)"
    if (-not (Test-Path -LiteralPath $target)) {
        git clone --no-checkout "https://github.com/$($source.Repo).git" $target
        if ($LASTEXITCODE) { throw 'Vulkan dependency download failed' }
        git -C $target checkout --detach $source.Commit
        if ($LASTEXITCODE) { throw 'Vulkan pinned checkout failed' }
    }
    $actual=git -C $target rev-parse HEAD
    if ($LASTEXITCODE -or $actual -ne $source.Commit) { throw "Unexpected revision in $target; preserve your changes and restore the pinned revision" }
}
if (-not $SkipCompiler) {
    $destination=Join-Path $projectRoot 'runtime/dxc-spirv-1.9.2609'
    if (-not (Test-Path -LiteralPath "$destination/bin/x64/dxc.exe")) {
        $archive=Join-Path $projectRoot 'runtime/downloads/dxc_2026_09_29.zip'
        New-Item -ItemType Directory -Path (Split-Path $archive) -Force | Out-Null
        if (-not (Test-Path -LiteralPath $archive)) {
            Invoke-WebRequest 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.9.2609/dxc_2026_09_29.zip' -OutFile $archive
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne 'AD31B1FC8443175D204F77A611FDB3EF2EC42759BDC2F1167368DE24A4A7E7F1') { throw 'DXC archive checksum mismatch' }
        # Only the pinned official archive is expanded, within the private runtime.
        Expand-Archive -LiteralPath $archive -DestinationPath $destination
    }
    Write-Host "SPIR-V compiler: $destination/bin/x64/dxc.exe"
}
Write-Host 'Vulkan sources ready. Run app/scripts/build.ps1 to compile the workers.'
Write-Host 'The Vulkan loader and GPU driver must already be installed by the hardware vendor.'
