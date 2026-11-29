---
id: quest
title: Run a standalone shader on Quest
description: Compile on Windows and execute the Vulkan fixture on an authorised Android ARM64 device.
section: Android and Quest
order: 40
revision: 1
previous: unreal-cook
next: unreal-android
---

The standalone runner executes compute, offscreen raster and supported inline RayQuery under the Android shell. It shares projects, validation, memory and exports with desktop experiments. It does not replace shaders in another installed game. Cooked Unreal APK trials use a [separate harness](doc:unreal-android).

## Prepare the worker {#build}

Run the Windows setup first. Install Android platform-tools, an NDK, Ninja and CMake 3.24+. Build with `powershell -ExecutionPolicy Bypass -File app/scripts/build-android.ps1`. SDK discovery uses `ANDROID_HOME`, `ANDROID_SDK_ROOT`, then the Windows local SDK directory. The script does not install SDK packages.

The output is `runtime/android-arm64/cysf-vulkan-worker`, ARM64/API 29+, with a build receipt. `CYSF_ANDROID_WORKER` and `CYSF_ADB` select explicit worker/ADB paths. A neighbouring build receipt must match the selected worker hash.

## Authorise and connect {#connect}

Enable developer mode and USB debugging, connect the headset and accept debugging authorisation inside it. Check `adb devices`. Automatic selection requires exactly one authorised device; otherwise pass `--android-device SELECTOR`.

```powershell
$py = './runtime/python/Scripts/python.exe'
& $py app/cysf.py devices --backend vulkan --execution-target android
& $py app/cysf.py capabilities --backend vulkan --execution-target android
powershell -ExecutionPolicy Bypass -File app/scripts/demo-quest.ps1
```

**Expected result:** the Android GPU identity appears, the reference/correct/incorrect cases are evaluated on the device, and a resumable export is produced. An ADB time is not a GPU time.

## Keep the execution target {#run}

Use `app/demo/project.vulkan.cysf.json` with `run`, and keep `--execution-target android` on run/candidate/compile/optimise operations. The project chooses Vulkan; the operation chooses Android. There is no desktop fallback. Saved Android experiments require the same device/firmware/compiler/worker identities to continue.

Reports separate GPU timestamps from upload/process/download wall times and retain Android/SoC/driver/compiler identity. Battery/thermal readings may be unavailable; battery temperature is not GPU temperature. Clocks, power and XR load are not controlled. Repeat under representative conditions before interpreting a gain.

Cancellation stops the owned bridge and attempts cleanup of its unique run directory. Device disconnection can prevent immediate cleanup; the device-side deadline bounds a live trial when available. Other applications are not stopped. For errors, use [ADB troubleshooting](doc:troubleshooting#adb).
