param(
 [Parameter(Mandatory=$true)][string]$Engine,
 [Parameter(Mandatory=$true)][string]$HostProject,
 [Parameter(Mandatory=$true)][string]$Destination,
 [string[]]$Maps=@('/Game/CysfScene/Scene'),
 [string]$Sdk='', [string]$Ndk='', [string]$Java='', [switch]$SkipBuild
)
$ErrorActionPreference='Stop'
$engineRoot=(Resolve-Path -LiteralPath $Engine).Path
$projectFile=(Resolve-Path -LiteralPath $HostProject).Path
$outputRoot=[System.IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $outputRoot) { throw 'Choose a new Android package output directory.' }
if ([System.IO.Path]::GetExtension($projectFile) -ne '.uproject') { throw 'An Unreal project is required.' }
if ($Maps.Count -lt 1 -or $Maps.Count -gt 32) { throw 'Choose one to 32 maps.' }
foreach ($map in $Maps) { if ($map -notmatch '^/(Game|Engine|[A-Za-z][A-Za-z0-9_]*)/[A-Za-z0-9_/]+$') { throw 'Invalid Unreal map package.' } }
if (-not $Sdk) { $Sdk=$env:ANDROID_HOME }
if (-not $Sdk) { $Sdk=Join-Path $env:LOCALAPPDATA 'Android/Sdk' }
if (-not $Ndk) { $Ndk=Join-Path $Sdk 'ndk/25.1.8937393' }
if (-not $Java) { $Java=$env:JAVA_HOME }
if (-not $Java) { $Java='C:/Program Files/Java/jdk-17' }
foreach ($file in @("$Ndk/source.properties","$Java/bin/java.exe","$Sdk/platforms/android-34/android.jar")) {
 if (-not (Test-Path -LiteralPath $file)) { throw "Missing Android build dependency: $file" }
}
$env:ANDROID_HOME=$Sdk;$env:NDKROOT=$Ndk;$env:JAVA_HOME=$Java
New-Item -ItemType Directory -Path $outputRoot | Out-Null
$projectName=[System.IO.Path]::GetFileNameWithoutExtension($projectFile)
if (-not (Test-Path -LiteralPath "$engineRoot/Engine/Binaries/Win64/UnrealPak.exe")) {
 & "$engineRoot/Engine/Build/BatchFiles/Build.bat" UnrealPak Win64 Development -NoDebugInfo -MaxParallelActions=8 -WaitMutex *> "$outputRoot/unrealpak-build.engine.log"
 if ($LASTEXITCODE) { throw "UnrealPak build failed; inspect $outputRoot/unrealpak-build.engine.log" }
}
if (-not $SkipBuild) {
 # A refreshed harness may add translation units to an existing host.
 # Rebuild the source inventory instead of reusing a stale UBT makefile.
 & "$engineRoot/Engine/Build/BatchFiles/Build.bat" $projectName Android Development "-Project=$projectFile" -NoUBTMakefiles -NoDebugInfo -MaxParallelActions=8 -WaitMutex *> "$outputRoot/build.engine.log"
 if ($LASTEXITCODE) { throw "Android/editor build failed; inspect $outputRoot/build.engine.log" }
 & "$engineRoot/Engine/Build/BatchFiles/Build.bat" "$($projectName)Editor" Win64 Development "-Project=$projectFile" -NoUBTMakefiles -NoDebugInfo -MaxParallelActions=8 -WaitMutex *> "$outputRoot/editor-build.engine.log"
 if ($LASTEXITCODE) { throw "Editor build failed; inspect $outputRoot/editor-build.engine.log" }
}
$uat=@('BuildCookRun',"-project=$projectFile",'-noP4','-platform=Android','-cookflavor=ASTC','-clientconfig=Development',
 '-skipbuild','-nocompile','-nocompileeditor','-cook',('-map='+($Maps -join '+')),'-pak','-stage','-package','-archive',
 "-archivedirectory=$outputRoot/archive",'-unattended','-utf8output')
& "$engineRoot/Engine/Build/BatchFiles/RunUAT.bat" @uat *> "$outputRoot/package.engine.log"
if ($LASTEXITCODE) { throw "Android packaging failed; inspect $outputRoot/package.engine.log" }
Write-Host 'Cook and archive completed; checking embedded APK data.'
$materialFailure=Select-String -LiteralPath "$outputRoot/package.engine.log" -Pattern "Failed to compile Material for platform|doesn't have a valid ShaderMap" -Quiet
if ($materialFailure) { throw "Material compilation fell back or has no valid shader map; this APK cannot qualify that scene. Inspect $outputRoot/package.engine.log" }
$apks=@(Get-ChildItem -LiteralPath "$outputRoot/archive" -Recurse -Filter '*.apk' -File)
if ($apks.Count -ne 1) { throw 'Expected exactly one standalone APK; bundles/split APKs require a different installer.' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive=[System.IO.Compression.ZipFile]::OpenRead($apks[0].FullName)
try {
 $data=$archive.GetEntry('assets/main.obb.png')
 if (-not $data -or $data.Length -le 0) { throw 'Packaged APK is missing embedded cooked data. Use Unreal default staging and bPackageDataInsideApk=True.' }
} finally { $archive.Dispose() }
$receipt=@{schemaVersion=1;platform='Android_ASTC';configuration='Development';project=$projectFile;maps=$Maps;
 engine_build=(Get-Content -LiteralPath "$engineRoot/Engine/Build/Build.version" -Raw | ConvertFrom-Json);
 apk=$apks[0].FullName;apk_sha256=(Get-FileHash -LiteralPath $apks[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant();
 # Provider metadata on Get-Content strings causes recursive JSON expansion in Windows PowerShell 5.1.
 ndk=(@([System.IO.File]::ReadAllLines("$Ndk/source.properties") | Where-Object { $_ -match '^Pkg.Revision' }) -join '; ');runtime_validated=$false;benchmarked=$false}
$receipt | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath "$outputRoot/package.json" -Encoding utf8
Write-Host "Android package receipt: $outputRoot/package.json"
