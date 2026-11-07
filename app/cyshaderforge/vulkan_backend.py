"""HLSL -> validated DXC SPIR-V -> isolated Vulkan worker; no Vulkan Python ABI."""

from pathlib import Path
import hashlib
import json
import os
import platform
import subprocess
import sys
from cytools_core import CyToolError
from cytools_core.workers import ProcessWorker
from . import __version__
from .backend import find_spirv_dxc, dxc_path
from .project import ROOT, check_source, digest, write_json
from .pipeline import compile_pipeline, execution_pipeline, graphics


def vulkan_worker_path():
    path = Path(os.environ.get("CYSF_VULKAN_WORKER", ROOT / "runtime/build/Release/cysf-vulkan-worker.exe"))
    if not path.is_file():
        raise CyToolError("MissingDependency", "Build the Vulkan worker with app/scripts/build.ps1")
    return path.resolve()


class VulkanBackend:
    id = "vulkan"

    def __init__(self, adapter=0, timeout=60, debug=False):
        self.adapter, self.debug = adapter, debug
        self.probe_timeout = max(20, min(timeout, 120))
        self.worker = vulkan_worker_path()
        # Device discovery works before the SPIR-V compiler is installed.
        self.dxc = None
        self.gpu = ProcessWorker([str(self.worker)], idle_timeout=timeout)
        self.compiler = ProcessWorker(
            [sys.executable, str(Path(__file__).with_name("compile_worker.py"))], idle_timeout=timeout
        )
        self._probe = None

    def probe(self):
        completed = subprocess.run(
            [str(self.worker), "--probe"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=self.probe_timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode:
            raise CyToolError("BackendError", f"Vulkan discovery worker exited with {completed.returncode}")
        response = json.loads(completed.stdout)
        if not response.get("ok"):
            raise CyToolError("BackendError", response.get("error", "Vulkan discovery failed"))
        self._probe = response
        return response["adapters"]

    def environment(self):
        if self._probe is None:
            self.probe()
        adapters = self._probe["adapters"]
        if self.adapter < 0 or self.adapter >= len(adapters):
            raise ValueError("Vulkan adapter index not available")
        if self.dxc is None:
            self.dxc = find_spirv_dxc()
        module_root = Path(__file__).parent
        implementation = {
            p.relative_to(module_root).as_posix(): digest(p)
            for p in sorted(module_root.rglob("*"))
            if p.is_file() and p.suffix in (".py", ".json")
        }
        version = subprocess.run(
            [str(self.dxc), "--version"], capture_output=True, text=True, encoding="utf-8", timeout=10
        )
        if version.returncode:
            raise CyToolError("MissingDependency", f"SPIR-V DXC cannot run (exit {version.returncode})")
        loader = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/vulkan-1.dll"
        return {
            "hardware": adapters[self.adapter],
            "os": platform.platform(),
            "python": platform.python_version(),
            "application_version": __version__,
            "implementation_sha256": hashlib.sha256(json.dumps(implementation, sort_keys=True).encode()).hexdigest(),
            "compiler": {
                "path": str(self.dxc),
                "sha256": digest(self.dxc),
                "dxcompiler_sha256": digest(self.dxc.with_name("dxcompiler.dll")),
                "version": version.stdout.strip(),
                "target_env": "vulkan1.2",
                "binding_map": {"set": 0, "srv_offset": 0, "uav_offset": 32, "cbuffer_b0": 64},
            },
            "worker_sha256": digest(self.worker),
            "debug_layer": self.debug,
            "vulkan_loader": {"path": str(loader), "sha256": digest(loader) if loader.is_file() else None},
            "available_layers": self._probe.get("available_layers", []),
            "layer_environment": {
                key: os.environ.get(key)
                for key in (
                    "VK_INSTANCE_LAYERS",
                    "VK_LAYER_PATH",
                    "VK_LOADER_LAYERS_ENABLE",
                    "VK_LOADER_LAYERS_DISABLE",
                    "VK_LAYER_ENABLES",
                    "VK_LAYER_DISABLES",
                )
            },
        }

    def compile(self, context, project, source_dir, output):
        if project["backend"] != "vulkan":
            raise ValueError("Project/backend mismatch")
        check_source(project, source_dir)
        env = self.environment()
        source = project["source"]
        if "-enable-16bit-types" in source["options"] and not project['constraints']['allow_precision_change']:
            raise ValueError('16-bit compilation forbidden by precision constraints')
        args = [
            str(self.dxc),
            dxc_path(source_dir / source["file"]),
            "-T",
            source["profile"],
            "-Fo",
            dxc_path(output),
            "-HV",
            "2021",
            "-spirv",
            "-fspv-target-env=vulkan1.2",
        ]
        if project['schemaVersion'] >= 2 and env['hardware'].get('numeric_features', {}).get('scalar_block_layout'):
            args += ['-fvk-use-dx-layout']
        if not source['profile'].startswith('lib_'):
            args += ['-E', source['entry']]
        elif source.get('stage'):
            args += ['-exports', source['entry']]
        if source['profile'].startswith(('as_', 'ms_', 'ps_')):
            args += ['-fspv-extension=SPV_EXT_mesh_shader']
        if source['profile'].startswith('lib_'):
            args += ['-fspv-extension=SPV_KHR_ray_tracing']
        if any(r.get('type') == 'acceleration_structure' for r in project['resources']):
            args += ['-fspv-extension=SPV_KHR_ray_query']
        for space in sorted({0, *(r.get('space', 0) for r in project['resources'])}):
            for kind, offset in [('t', 0), ('u', 32), ('b', 64), ('s', 96)]:
                args += [f'-fvk-{kind}-shift', str(offset), str(space)]
        args += source['options']
        if not project["constraints"]["allow_approximation"] and "-Gis" not in args:
            args.append("-Gis")
        for key, value in source.get("definitions", {}).items():
            args += ["-D", key + "=" + value]
        response = self.compiler.run(context, {"command": args, "cwd": dxc_path(source_dir)})
        write_json(output.with_suffix(".compile.json"), response)
        if not response["ok"]:
            raise CyToolError(
                "CompileError",
                response["stderr"].strip() or response["stdout"].strip() or f"DXC exited with {response['exit_code']}",
            )
        if not output.is_file() or output.stat().st_size < 20 or output.read_bytes()[:4] != b"\x03\x02\x23\x07":
            raise CyToolError("CompileError", "DXC did not produce a valid SPIR-V container")
        response.update(artifact=str(output), format="spv", sha256=digest(output), project=project)
        from .spirv_metrics import inspect

        response['spirv_metrics'] = inspect(output)
        return compile_pipeline(self, context, project, source_dir, output, response)

    def execute(self, context, compiled, case, resources, *, benchmark=False, directory=None):
        if benchmark and (compiled.get('project') or {}).get('benchmark', {}).get('stable_power_state'):
            raise ValueError(
                'benchmark.stable_power_state is D3D12-only; on Quest use benchmark.device_performance_levels'
            )
        config = compiled["project"]["benchmark"]
        request = {
            "adapter": self.adapter,
            "debug": self.debug,
            "spirv": compiled["artifact"],
            "entry": compiled["project"]["source"]["entry"],
            "resources": resources,
            "constants": case["constants"],
            "warmup": config["warmup"] if benchmark else 0,
            "repetitions": config["repetitions"] if benchmark else 1,
        }
        if "groups" in case:
            request["groups"] = case["groups"]
        else:
            request["elements"] = case.get("elements", [case["count"], 1, 1])
        if 'pipeline' in compiled:
            request['pipeline'] = execution_pipeline(compiled, directory)
        response = self.gpu.run(context, request)
        if not response.get("ok"):
            raise CyToolError(response.get("code", "BackendError"), response.get("error", "Vulkan worker failed"))
        if response["hardware"] != self.environment()["hardware"]:
            raise CyToolError("HardwareChanged", "Vulkan hardware/driver identity changed during experiment")
        return response
