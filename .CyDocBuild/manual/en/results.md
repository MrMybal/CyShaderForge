---
id: results
title: Interpret validation and timings
description: Distinguish correct outputs, usable measurements and claims that require host validation.
section: Experiments
parent: desktop
order: 12
revision: 1
previous: quickstart
next: desktop
---

## Read the decision first {#decisions}

| Observation | Meaning | Next action |
| --- | --- | --- |
| Compilation succeeded | The compiler accepted this context | Check execution and outputs |
| Output mismatch | Declared observable values differ | Inspect indices and maximum errors; correct the candidate |
| Correct, slower candidate | Valid on the cases, no speedup | Retain as an intermediate if useful |
| Unstable/non-comparable timing | Evidence cannot support a numerical gain | Check conditions and timestamp resolution, then repeat |
| Scene `passed` | Declared host cases passed | Keep the exact scene/resource/hardware scope |
| Scene `inconclusive` | Reference unstable or probe not visible, for example | Fix the scenario before judging the candidate |
| Campaign `finished` | Every row has a terminal decision | Read passed/rejected/inconclusive counts separately |

## Numerical comparisons {#numeric}

Integer outputs are exact. Floating-point comparisons use:

```text
abs(actual - reference) <= absolute_tolerance + relative_tolerance * abs(reference)
```

The project also declares nonfinite handling. `reject` rejects NaN/Inf pairs; `same` accepts two NaNs or infinities with the same sign. Inspect the differing count, maximum errors and first failing indices. If independent expected outputs exist, the original must pass them too. Passing the original alone is insufficient when the original is wrong.

## Understand the measured interval {#timing}

Standalone benchmarks retain GPU timestamps, warmups, repeated raw samples, medians, dispersion and paired original/candidate order. Compilation, initialisation and transfers are separate. Transfers use host wall time, not GPU time. Outputs are reset between trials. Multipass totals include the chain's barriers; per-pass intervals should not be summed to reconstruct the total.

The stencil policy uses four alternating pairs at two sizes, 10 warmups and 31 samples per measured run. Read the saved project's policy for other workloads. Zero or unresolved intervals produce a non-comparable result and `null` gains; `null` is not 0%.

## Keep the scope attached {#scope}

Desktop D3D12/Vulkan paths have been exercised on NVIDIA and AMD integrated graphics. UE 5.5–5.8 plugin capture/compilation results do not establish the same scene/cook coverage on every version. Named UE 5.5.4 scenes and Quest 3/Adreno 740 cases are narrower proofs. Other GPUs, firmware, permutations, scenes and host versions require their own tests.

Static SPIR-V metrics describe instructions and binary structure; they do not estimate runtime. Identical binaries do not substantiate an optimisation. Cooked Android scene validation keeps `benchmarked: false` and no performance gain. XR frame samples, SceneCapture intervals and isolated dispatch timings have different scopes. Use representative host trials before making game-level claims.
