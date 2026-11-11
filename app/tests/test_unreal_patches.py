"""Patch generation against both engine layouts, without modifying an installed engine."""

import importlib.util
import json
from pathlib import Path

import pytest


def load_generator():
    path = Path(__file__).resolve().parents[2] / 'integrations/unreal/generate_runtime_patch.py'
    spec = importlib.util.spec_from_file_location('cysf_runtime_patch', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.generate


@pytest.mark.parametrize('minor', [5, 6, 7, 8])
def test_runtime_patch_uses_the_versioned_layout_and_leaves_engine_unchanged(tmp_path, minor):
    engine = tmp_path / 'engine'
    version = engine / 'Engine/Build/Build.version'
    version.parent.mkdir(parents=True)
    version.write_text(json.dumps({'MajorVersion': 5, 'MinorVersion': minor}))
    relative = 'Engine/Source/Runtime/RenderCore/Private/' + (
        'ShaderLibrary/ShaderMapResourceSharedCode.cpp' if minor >= 8 else 'ShaderCodeLibrary.cpp'
    )
    source = engine / relative
    source.parent.mkdir(parents=True)
    original = (
        '#include "ShaderCodeLibrary.h"\n'
        'void Create()\n{\n'
        '\tTRefCountPtr<FRHIShader> CreatedShader = LibraryInstance->GetOrCreateShader(LibraryShaderIndex, bRequired);\n'
        '}\n'
    )
    source.write_bytes(original.replace('\n', '\r\n').encode())
    before = source.read_bytes()
    destination = tmp_path / 'runtime.patch'
    result = load_generator()(engine, destination)
    patch = destination.read_text()
    assert result['source'] == relative and result['installed_engine_modified'] is False
    assert 'b/' + relative in patch and 'CysfRuntime::CookedShader().Broadcast' in patch
    assert source.read_bytes() == before
    assert not (engine / 'Engine/Source/Runtime/RenderCore/Public/CysfRuntimeShaderHooks.h').exists()


def test_missing_runtime_source_reports_a_layout_error(tmp_path):
    version = tmp_path / 'Engine/Build/Build.version'
    version.parent.mkdir(parents=True)
    version.write_text(json.dumps({'MajorVersion': 5, 'MinorVersion': 8}))
    destination = tmp_path / 'generated/runtime.patch'
    with pytest.raises(ValueError, match='Runtime shader library source is missing.*ShaderMapResourceSharedCode'):
        load_generator()(tmp_path, destination)
    assert not destination.parent.exists()
