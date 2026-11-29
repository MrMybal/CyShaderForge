---
id: desktop
title: Find your way around the desktop
description: Open a project, save edits, inspect variants and choose the appropriate task panel.
section: Experiments
order: 10
revision: 1
previous: results
next: experiments
---

## Start with a saved project {#project}

Launch `CyShaderForge.exe`. In **Project**, open a `project.cysf.json` or choose an example. Discover GPUs for the selected backend and execution target. Edit the source and test drafts, then use **Save source and tests** before running the reference. Changing a draft alone does not change the saved experiment.

**Run reference** creates the baseline. Use **Variants** to inspect the history, compare sources, choose a parent and export the selected result. The source comparison and validation/measurement panes help explain why an attempt was retained or rejected.

## Choose a panel {#panels}

| Panel | Use it for |
| --- | --- |
| Project / Variants | Source, test settings, reference runs, history and export |
| Agent / MCP | Prepare context and submit complete candidate HLSL |
| Assistant | A tool-capable model connection and chat; enable changes for a message when writes are intended |
| Coverage | Actual compile/execute/validate/benchmark capabilities of the selected GPU |
| Fonctions HLSL / Mémoire | Local function discovery and retained transformation evidence |
| Unreal / Lots Unreal | Native capture, compilation, selected jobs and batches |
| Scènes en lot | Resumable scene validation suites |
| Quest / XR / Campagnes Quest | Cooked Android trials and prepared campaigns |
| Options | Language, theme, text size, configuration, licences and installed updates |

Some task labels retain their French spelling in the current UI. The manual uses the same operation identifiers in both languages.

## Jobs, preferences and help {#jobs}

The shared progress area shows the active job. **Stop** requests cancellation of the owned worker; wait for a terminal state before starting another trial. **Logs** can be copied for diagnosis. A transport response may arrive before an asynchronous job completes.

Save preferences/configuration in **Options**. Choose English or French there. Use **Help** or **F1** to open the local manual at the current panel's topic; the full `Documentation` folder must stay beside the application. The manual's language follows the selected application language when opened.
