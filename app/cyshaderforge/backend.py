"""Backend contract: the orchestrator has no dependency on DirectX objects."""

from __future__ import annotations
from pathlib import Path
from typing import Protocol
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from .jobs import CyToolError
from .process_worker import ProcessWorker
from .project import ROOT, check_source, digest, write_json
from .app_paths import MANAGED
from . import __version__
from .pipeline import compile_pipeline, execution_pipeline, graphics, compile_only


class Backend(Protocol):
    id: str

    def probe(self) -> list[dict]: ...
    def environment(self) -> dict: ...
    def compile(self, context, project: dict, source_dir: Path, output: Path) -> dict: ...
    def execute(
        self,
        context,
        compiled: dict,
        case: dict,
        resources: list[dict],
        *,
        benchmark: bool,
        directory: Path | None = None,
    ) -> dict: ...


def developer_mode() -> bool:
    """ID3D12Device::SetStablePowerState removes the device unless Windows developer mode is on."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock'
        ) as key:
            return winreg.QueryValueEx(key, 'AllowDevelopmentWithoutDevLicense')[0] == 1
    except (ImportError, OSError):
        return False


def dxc_path(path: Path) -> str:
    """DXC needs extended Win32 paths for deep session/experiment directories."""
    value = str(path.resolve())
    if os.name == 'nt' and not value.startswith('\\\\?\\'):
        value = '\\\\?\\UNC\\' + value[2:] if value.startswith('\\\\') else '\\\\?\\' + value
    return value


def find_dxc() -> Path:
    if os.getenv("CYSF_DXC"):
        p = Path(os.environ["CYSF_DXC"])
    elif MANAGED:
        p = ROOT / 'runtime/dxc-spirv-1.9.2609/bin/x64/dxc.exe'
    elif shutil.which("dxc"):
        p = Path(shutil.which("dxc"))
    else:
        bins = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Windows Kits/10/bin"
        choices = sorted(bins.glob("10.*/x64/dxc.exe"), key=lambda p: tuple(map(int, p.parents[1].name.split('.'))))
        if not choices:
            raise CyToolError("MissingDependency", "DXC not found. Install the Windows SDK or set CYSF_DXC.")
        p = choices[-1]
    if not p.is_file() or not p.with_name("dxcompiler.dll").is_file():
        raise CyToolError("MissingDependency", "DXC and dxcompiler.dll must share a directory")
    return p.resolve()


def find_spirv_dxc() -> Path:
    """Keep the SPIR-V compiler separate from Windows SDK DXC (often DXIL-only)."""
    if os.getenv("CYSF_DXC_SPIRV"):
        p = Path(os.environ["CYSF_DXC_SPIRV"])
    else:
        p = ROOT / "runtime/dxc-spirv-1.9.2609/bin/x64/dxc.exe"
        if not p.is_file():
            sdk = os.getenv("VULKAN_SDK")
            if sdk and (Path(sdk) / "Bin/dxc.exe").is_file():
                p = Path(sdk) / "Bin/dxc.exe"
            else:
                raise CyToolError(
                    "MissingDependency", "SPIR-V DXC missing. Run app/scripts/setup-vulkan.ps1 or set CYSF_DXC_SPIRV."
                )
    if not p.is_file() or not p.with_name("dxcompiler.dll").is_file():
        raise CyToolError("MissingDependency", "SPIR-V DXC requires dxc.exe and dxcompiler.dll in the same directory")
    return p.resolve()


def worker_path() -> Path:
    p = Path(os.environ.get("CYSF_WORKER", ROOT / "runtime/build/Release/cysf-worker.exe"))
    if not p.is_file():
        raise CyToolError("MissingDependency", "Build the native worker with app/scripts/build.ps1")
    return p.resolve()


class D3D12Backend:
    id = "d3d12"

    def __init__(self, adapter=0, timeout=60, debug=False):
        self.adapter, self.debug = adapter, debug
        self.probe_timeout = max(20, min(timeout, 120))
        self.worker = worker_path()
        self.dxc = find_dxc()
        self.gpu = ProcessWorker([str(self.worker)], idle_timeout=timeout)
        self.compiler = ProcessWorker(
            [sys.executable, str(Path(__file__).with_name("compile_worker.py"))], idle_timeout=timeout
        )
        self._hardware = None

    def probe(self):
        response = json.loads(
            subprocess.check_output(
                [str(self.worker), "--probe"],
                timeout=self.probe_timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        )
        if not response["ok"]:
            raise CyToolError("BackendError", response["error"])
        return response["adapters"]

    def environment(self):
        if self._hardware is None:
            adapters = self.probe()
            if self.adapter >= len(adapters):
                raise ValueError("Adapter index not available")
            self._hardware = adapters[self.adapter]
        module_root = Path(__file__).parent
        implementation = {
            p.relative_to(module_root).as_posix(): digest(p)
            for p in sorted(module_root.rglob("*"))
            if p.is_file() and p.suffix in (".py", ".json")
        }
        implementation_hash = hashlib.sha256(json.dumps(implementation, sort_keys=True).encode()).hexdigest()
        return {
            "hardware": self._hardware,
            "os": platform.platform(),
            "python": platform.python_version(),
            "application_version": __version__,
            "implementation_sha256": implementation_hash,
            "compiler": {
                "path": str(self.dxc),
                "sha256": digest(self.dxc),
                "dxcompiler_sha256": digest(self.dxc.with_name("dxcompiler.dll")),
                "version": subprocess.check_output([str(self.dxc), "--version"], timeout=10, text=True).strip(),
            },
            "worker_sha256": digest(self.worker),
            "debug_layer": self.debug,
        }

    def compile(self, context, project, source_dir, output):
        check_source(project, source_dir)
        env = self.environment()
        source = project["source"]
        requested = 0x60 + int(source["profile"][-1])
        if not compile_only(project) and requested > env["hardware"]["shader_model"]:
            raise ValueError("Shader model exceeds adapter capability")
        if "-enable-16bit-types" in source["options"] and not project["constraints"]["allow_precision_change"]:
            raise ValueError("16-bit compilation forbidden by precision constraints")
        args = [
            str(self.dxc),
            dxc_path(source_dir / source["file"]),
            "-T",
            source["profile"],
            "-Fo",
            dxc_path(output),
            "-HV",
            "2021",
            *source["options"],
        ]
        if not source['profile'].startswith('lib_'):
            args += ['-E', source['entry']]
        elif source.get('stage'):
            args += ['-exports', source['entry']]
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
        response.update(artifact=str(output), format="dxil", sha256=digest(output), project=project)
        return compile_pipeline(self, context, project, source_dir, output, response)

    def execute(self, context, compiled, case, resources, *, benchmark=False, directory=None):
        config = compiled["project"]["benchmark"]
        request = {
            "adapter": self.adapter,
            "debug": self.debug,
            "dxil": compiled.get("artifact", compiled.get("dxil")),
            "dxcompiler": str(self.dxc.with_name("dxcompiler.dll")),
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
        if benchmark and config.get('stable_power_state'):
            if not developer_mode():
                raise ValueError(
                    'benchmark.stable_power_state requires Windows developer mode; without it D3D12 removes the device'
                )
            request['stable_power_state'] = True
        response = self.gpu.run(context, request)
        if not response.get("ok"):
            raise CyToolError("BackendError", response.get("error", "Worker failed"))
        # The requested adapter cannot silently be replaced after a device/driver change.
        actual = {k: v for k, v in response["hardware"].items() if k not in ("timestamp_frequency_hz", "debug_layer")}
        if actual != self.environment()["hardware"]:
            raise CyToolError("HardwareChanged", "Adapter changed during experiment")
        return response


def create_backend(backend_id="d3d12", *, execution_target='desktop', android_device='', **options) -> Backend:
    if execution_target == 'android':
        if backend_id != 'vulkan':
            raise CyToolError('UnsupportedBackend', 'Android requires the Vulkan backend')
        from .android_backend import AndroidVulkanBackend

        return AndroidVulkanBackend(device=android_device, **options)
    if execution_target != 'desktop':
        raise ValueError('Unknown execution target')
    if android_device:
        raise ValueError('An Android device requires execution_target=android')
    if backend_id == "d3d12":
        return D3D12Backend(**options)
    if backend_id == "vulkan":
        from .vulkan_backend import VulkanBackend

        return VulkanBackend(**options)
    raise CyToolError("UnsupportedBackend", f"{backend_id}: backend not implemented")
