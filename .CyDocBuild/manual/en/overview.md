---
id: overview
title: Understand CyShaderForge
description: Turn an existing HLSL shader into a reproducible experiment, then decide what to keep.
section: Start here
order: 0
revision: 1
previous:
next: installation
---

CyShaderForge helps shader developers test AI-assisted HLSL transformations on real GPUs. Start with a shader and its resources, define expected outputs and constraints, compare candidates, and export a chosen result. The exported shader needs no AI model.

## Choose a starting point {#getting-started}

| Your goal | Start with |
| --- | --- |
| Try a complete, small example | [First experiment](doc:quickstart) |
| Install or build the Windows app | [Installation](doc:installation) |
| Work in the desktop interface | [Find your way around](doc:desktop) |
| Test a shader from Unreal | [Unreal workflow](doc:unreal) |
| Execute on Meta Quest | [Standalone Android runner](doc:quest) or [Unreal Android](doc:unreal-android) |
| Diagnose an unexpected result | [Troubleshooting](doc:troubleshooting) |

## What an experiment proves {#scope}

Compilation, execution, correct output and a measured improvement are separate outcomes. Passing the declared cases establishes correctness for those cases. Timing belongs to the recorded GPU, driver, compiler, backend and conditions. A faster isolated shader still needs representative validation in its host application.

```diagram
{"type":"flow","title":"From source to a reusable result","description":"Only candidates with acceptable outputs proceed to performance comparison. The host application remains a separate validation step.","nodes":[{"id":"project","label":"Source, resources, test cases","x":0,"y":0},{"id":"validate","label":"Compile and compare outputs","x":260,"y":0},{"id":"measure","label":"Measure eligible candidates","x":520,"y":0},{"id":"export","label":"Export and validate in the host","x":780,"y":0}],"edges":[{"from":"project","to":"validate"},{"from":"validate","to":"measure"},{"from":"measure","to":"export"}]}
```

## The objects you will use {#concepts}

- **Project:** source, includes, resources, fixtures, numerical rules and benchmark policy in `project.cysf.json`.
- **Experiment:** an immutable reference snapshot plus a branchable history of candidate attempts and their evidence.
- **Variant:** one proposed transformation, linked to its parent. A rejected variant remains useful history.
- **Export:** a portable selected result, reports and resumable experiment. Export before an MCP task's temporary workspace is cleaned up.
- **Host validation:** an Unreal or other application scenario checking the resources and passes that actually use the shader.

Windows x64 is the desktop target. D3D12 and Vulkan have distinct device lists and capability checks. The Android ARM64 runner uses Vulkan over ADB. Consult [supported pipelines](doc:pipelines#support) before preparing a workload.

## Read the manual {#navigation}

Use the topic tree for reference and the previous/next links for a learning path. Search with **Ctrl+K**; results can open the relevant section directly. Switch between English and French without changing the topic. **My space** holds bookmarks and personal notes; their persistence depends on browser storage. Diagrams enlarge inside the reader and close with Escape. Graphs scroll with the page until you choose **Explore graph**.
