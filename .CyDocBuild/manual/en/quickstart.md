---
id: quickstart
title: Run your first experiment
description: Validate the reference, compare a correct and an incorrect candidate, then export.
section: Start here
parent: overview
order: 2
revision: 1
previous: installation
next: results
---

**Goal:** use the supplied integer stencil to see a complete experiment without an AI provider. You need a prepared [Windows checkout](doc:installation#source) and a compatible GPU. Run commands from the repository root. For an installed copy, use `runtime/python/python.exe` in place of `runtime/python/Scripts/python.exe`; developer demo scripts require the source checkout.

## Choose the device {#device}

```powershell
$py = '.\runtime\python\Scripts\python.exe'
& $py app/cysf.py devices
& $py app/cysf.py capabilities --backend d3d12 --adapter 0
```

Choose an index from the list for the backend you will actually use. For Vulkan, add `--backend vulkan` to device discovery and use the Vulkan project below.

**Expected result:** the report names your physical GPU and separates compile, execute, validate and benchmark capabilities. If discovery fails, start with [device diagnosis](doc:troubleshooting#device).

## Run the complete demonstration {#demo}

```powershell
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend d3d12 -Adapter 0
# Alternative, in a separate experiment:
powershell -ExecutionPolicy Bypass -File app/scripts/demo.ps1 -Backend vulkan -Adapter 0
```

The script uses a new output directory. It checks the original against independent CPU expected outputs, evaluates the loop-unrolled candidate, rejects an intentionally wrong candidate, and exports the correct one. The nine correctness cases include partial thread groups, zero inputs, overflow and fixed random data.

**Expected result:** a reference passes, the correct candidate is retained and the incorrect candidate is rejected. The correct candidate may be slower; correctness does not promise speedup. Inspect the paths printed by the command.

## Repeat the steps yourself {#steps}

```steps
{"items":[{"title":"Create the reference","body":"Run the first command below and copy the returned experiment path. Use that path wherever `EXPERIMENT` appears.","result":"The original has saved source, input snapshots and validation results.","troubleshooting":"If the reference fails its oracle, resolve the input, resource or shader error before proposing a candidate."},{"title":"Prepare and compare","body":"Prepare context, then submit the two supplied candidates. Keep the returned IDs so you can identify the correct one.","result":"Both attempts appear in the same experiment with distinct decisions.","troubleshooting":"A rejected candidate is an expected demonstration result. Read its differences rather than treating it as a transport failure."},{"title":"Export the chosen result","body":"Inspect, select the correct variant ID and export to a new persistent directory.","result":"The export contains the shader, report, checksums and resumable experiment.","troubleshooting":"Choose an unused destination and export before cleaning up an MCP task."}]}
```

```powershell
& $py app/cysf.py run app/demo/project.cysf.json --adapter 0 --conditions 'Idle machine; clocks not locked'
& $py app/cysf.py prepare EXPERIMENT --strategy loop_unroll
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/unrolled.hlsl --adapter 0
& $py app/cysf.py candidate EXPERIMENT app/demo/variants/incorrect.hlsl --adapter 0
& $py app/cysf.py inspect EXPERIMENT
& $py app/cysf.py select EXPERIMENT VARIANT_ID
& $py app/cysf.py export EXPERIMENT NEW_EXPORT_DIRECTORY --variant VARIANT_ID
```

For Vulkan, start with `app/demo/project.vulkan.cysf.json`. `EXPERIMENT`, `VARIANT_ID` and `NEW_EXPORT_DIRECTORY` are values from your run, not literal example files. Read [results](doc:results) before deciding which transformation to keep.
