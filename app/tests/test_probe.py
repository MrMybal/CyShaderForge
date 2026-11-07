"""A slow but responsive driver must not be rejected by the old 20s probe limit."""

import json
import subprocess
from types import SimpleNamespace
from pathlib import Path
import pytest


@pytest.mark.parametrize('name', ['d3d12', 'vulkan'])
def test_default_discovery_accepts_observed_29_second_driver_latency(monkeypatch, name, tmp_path):
    from cyshaderforge import backend, vulkan_backend

    monkeypatch.setattr(backend, 'worker_path', lambda: tmp_path / 'worker.exe')
    monkeypatch.setattr(backend, 'find_dxc', lambda: tmp_path / 'dxc.exe')
    monkeypatch.setattr(vulkan_backend, 'vulkan_worker_path', lambda: tmp_path / 'vulkan.exe')
    expected = [{'index': 0, 'name': 'slow discovery fixture'}]

    def probe(command, **options):
        if options['timeout'] < 29:
            raise subprocess.TimeoutExpired(command, options['timeout'])
        data = json.dumps({'ok': True, 'adapters': expected})
        return data.encode() if name == 'd3d12' else SimpleNamespace(returncode=0, stdout=data)

    monkeypatch.setattr(subprocess, 'check_output' if name == 'd3d12' else 'run', probe)
    instance = backend.D3D12Backend() if name == 'd3d12' else vulkan_backend.VulkanBackend()
    assert instance.probe() == expected
