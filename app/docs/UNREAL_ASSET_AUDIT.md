# Unreal asset inspection and target Material capture


[Current user manual · English](../../Documentation/Documentation.html#/en/unreal/assets) · [Manuel utilisateur actuel · Français](../../Documentation/Documentation.html#/fr/unreal/assets)

The `unreal_capture` SDK/MCP operation now accepts `kind: "assets"` and
`kind: "material_target"`. Both run in an isolated Unreal commandlet with
`-nullrhi -nowrite`. They do not render through the desktop GPU. Asset inspection
also disables shader compilation. The Editor plugin must be rebuilt after updating
its source.

These paths have been exercised with a source build of Oculus Unreal 5.5.3. Other
engine versions require qualification. The core receives JSON and opaque compiler
captures; it does not depend on Unreal libraries or types.

## Inspect actual assets and placed components

Save a plan such as:

```json
{
  "schemaVersion": 1,
  "assets": ["/Game/Characters/Hero.Hero", "/Game/Materials/MI_Wall.MI_Wall"],
  "maps": ["/Game/Maps/Scene.Scene"]
}
```

```powershell
cysf unreal-capture assets --engine C:/UnrealEngine/UE_5.5 --host-project C:/Project/Game.uproject --source C:/Trials/assets.json --destination C:/Trials/asset-audit
```

The result, `asset-audit.json`, records mesh material slots, resolved parent/master
chains, scalar/vector/texture parameters, static switches, dependent functions and
Custom-expression source/includes. Maps list serialized actors' mesh components,
their meshes, assigned materials and instanced-mesh instance counts. The persistent
level is inspected explicitly: loading a saved world does not initialize its runtime
level array. A checkpoint is retained after each map. `complete` and `errors` report
missing assets; an inspection with missing assets is not a complete inventory.
`master_fully_rough` describes the base Material property; an instance may override
base properties, so it is not an effective per-instance shader-cost flag.

List streaming sublevels explicitly in the plan. Inspecting one world does not load
all its streaming levels, partition cells or runtime spawns. Asset-registry references
are useful to discover those additional worlds, but may include soft references and
alternative levels. Component counts and material references are not draw counts,
visibility measurements or GPU cost estimates. Function dependencies can include
Custom expressions removed by static switches; check the captured compiler source
before treating an expression as active.

The plan accepts at most 512 distinct asset paths and 32 distinct map paths. It never
saves project asset packages or changes material parameters. Loading project content
can still run its Editor initialization code; project logs remain available.

## Compile real Material permutations for the configured target

```json
{
  "schemaVersion": 1,
  "target_platform": "Android_ASTC",
  "shader_format": "SF_VULKAN_ES31_ANDROID",
  "shader_filter": "MobileBasePass",
  "materials": ["/Game/Materials/MI_Character.MI_Character"]
}
```

```powershell
cysf unreal-capture material_target --engine C:/UnrealEngine/UE_5.5 --host-project C:/Project/Game.uproject --source C:/Trials/materials.json --destination C:/Trials/mobile-materials --worker-timeout 1800
cysf unreal-jobs C:/Trials/mobile-materials/index.json
```

The engine's public `CompileMaterialsForRemoteRecompile` API compiles the selected
interfaces for the explicit platform. The format must be enabled by that project's
target-platform configuration. Instances that share a parent shader map resolve to
their effective static-permutation owner; both the requested interface and
`compiled_owner` are retained. Existing dynamic parameter values remain in the report.
No package is saved and no material GUID is regenerated.

This path requires the compiled source-engine capture hooks. A fresh audit key forces
actual compilation instead of accepting a cache hit. `shader_filter` is a nonempty
substring filter on shader name/debug group/source. `CysfShaderFormat` additionally
restricts captures to the requested compiler format, excluding unrelated Editor
startup jobs. The shader filter limits captured jobs, not all compilation work.

`material-target-capture.json` records compiled shader maps, their quality levels,
shader types, vertex factories, permutation IDs and compiler instruction/sampler
statistics. Such statistics are compiler reports, not measured GPU time. Diagnostic
compiler messages remain in the engine log. `index.json` enumerates fresh native
captures with hashes and is accepted by the existing job inventory, restartable
compilation batches, transformation history and export operations. Repeated source
jobs can share captures; capture counts need not equal Material-interface counts.

Each shader-map resource also records `capture_group`, obtained through Unreal's
native Material identity API. Use it to associate requested interfaces and quality
levels with captured jobs; matching only a Material name can conflate static
permutations. A temporary identity resource supports commandlets with NullRHI.

The [Material differential adapter](UNREAL_MATERIAL_DIFFERENTIAL.md) turns a verified
pixel capture into an identical-input attribute comparison project for the normal
SDK/MCP and CLI execution loop.

This establishes target compilation coverage. Output equivalence, exercised scene
coverage, GPU benchmarks and cook eligibility remain separate checks. It does not
automatically install overrides or qualify a performance gain.
