param([string]$Sdk='', [string]$Ndk='', [string]$CMake='')
$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path "$PSScriptRoot/../..").Path
if (-not $Sdk) { $Sdk=$env:ANDROID_HOME }
if (-not $Sdk) { $Sdk=$env:ANDROID_SDK_ROOT }
if (-not $Sdk) { $Sdk=Join-Path $env:LOCALAPPDATA 'Android/Sdk' }
if (-not $Ndk) {
    $installed=Get-ChildItem -LiteralPath "$Sdk/ndk" -Directory | Sort-Object { [version]$_.Name } -Descending
    if (-not $installed) { throw 'Install an Android NDK through SDK Manager, or pass -Ndk.' }
    $Ndk=$installed[0].FullName
}
if (-not $CMake) {
    $candidates=@((Get-Command cmake -ErrorAction SilentlyContinue).Source,
        "${env:ProgramFiles}/Microsoft Visual Studio/2022/Community/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe")
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) {
            $versionText=(& $candidate --version)[0]
            if ($versionText -match '(\d+\.\d+\.\d+)' -and [version]$Matches[1] -ge [version]'3.24.0') { $CMake=$candidate; break }
        }
    }
}
if (-not $CMake) { throw 'CMake >= 3.24 required; pass -CMake or install Visual Studio C++ CMake tools.' }
$ninja=(Get-Command ninja -ErrorAction SilentlyContinue).Source
if (-not $ninja) {
    $sdkCMake=Get-ChildItem -LiteralPath "$Sdk/cmake" -Directory | Sort-Object { [version]$_.Name } -Descending
    foreach ($entry in $sdkCMake) {
        $candidate=Join-Path $entry.FullName 'bin/ninja.exe'
        if (Test-Path -LiteralPath $candidate) { $ninja=$candidate; break }
    }
}
if (-not $ninja) { throw 'Ninja required (available in Android SDK CMake packages).' }
& $CMake -S $projectRoot -B "$projectRoot/runtime/android-arm64" -G Ninja "-DCMAKE_MAKE_PROGRAM=$ninja" `
    "-DCMAKE_TOOLCHAIN_FILE=$Ndk/build/cmake/android.toolchain.cmake" -DANDROID_ABI=arm64-v8a `
    -DANDROID_PLATFORM=android-29 -DANDROID_STL=c++_static -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE) { throw 'Android configure failed' }
& $CMake --build "$projectRoot/runtime/android-arm64" --parallel 4
if ($LASTEXITCODE) { throw 'Android build failed' }
$worker=Join-Path $projectRoot 'runtime/android-arm64/cysf-vulkan-worker'
$receipt=@{abi='arm64-v8a';min_api=29;configuration='Release';stl='c++_static';
    ndk_properties=[string](Get-Content -LiteralPath "$Ndk/source.properties" | Where-Object { $_ -match '^Pkg\.Revision\s*=' } | Select-Object -First 1);
    cmake_version=(& $CMake --version)[0];worker_sha256=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()}
$receipt | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$projectRoot/runtime/android-arm64/build-receipt.json" -Encoding utf8
Write-Host "Android ARM64 runner: $worker"
