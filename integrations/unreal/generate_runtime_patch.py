"""Generate an optional cooked-library qualification patch without changing the engine."""

import argparse
import difflib
import json
from pathlib import Path


def generate(engine, destination):
    engine = Path(engine).resolve()
    destination = Path(destination)
    version = json.loads((engine / 'Engine/Build/Build.version').read_text(encoding='utf-8-sig'))
    if version['MajorVersion'] != 5 or version['MinorVersion'] not in range(5, 9):
        raise ValueError('Expected Unreal 5.5 through 5.8')
    source = 'Engine/Source/Runtime/RenderCore/Private/ShaderCodeLibrary.cpp'
    header = 'Engine/Source/Runtime/RenderCore/Public/CysfRuntimeShaderHooks.h'
    before = (engine / source).read_text(encoding='utf-8-sig')
    include = '#include "ShaderCodeLibrary.h"\n'
    anchor = (
        '\tTRefCountPtr<FRHIShader> CreatedShader = LibraryInstance->GetOrCreateShader(LibraryShaderIndex, bRequired);'
    )
    if before.count(include) != 1 or before.count(anchor) != 1 or 'CysfRuntimeShaderHooks.h' in before:
        raise ValueError('Runtime library anchors changed or patch already applied')
    after = before.replace(
        include,
        include
        + '#include "CysfRuntimeShaderHooks.h"\n\nnamespace CysfRuntime { FCookedShader& CookedShader() { static FCookedShader Event; return Event; } }\n',
        1,
    )
    after = after.replace(
        anchor,
        '\tTRefCountPtr<FRHIShader> CreatedShader;\n'
        '\tCysfRuntime::CookedShader().Broadcast(GetShaderHash(ShaderIndex).ToString(), CreatedShader);\n'
        '\tif (!CreatedShader) CreatedShader = LibraryInstance->GetOrCreateShader(LibraryShaderIndex, bRequired);',
        1,
    )
    text = ''.join(
        difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), fromfile='a/' + source, tofile='b/' + source
        )
    )
    addition = (Path(__file__).parent / 'EngineExtension/CysfRuntimeShaderHooks.h').read_text(encoding='utf8')
    text += ''.join(difflib.unified_diff([], addition.splitlines(True), fromfile='/dev/null', tofile='b/' + header))
    if destination.exists():
        raise ValueError('Choose a new runtime patch file')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding='utf8', newline='')
    return {
        'engine': version,
        'patch': str(destination),
        'installed_engine_modified': False,
        'scope': 'optional cooked-library RHI creation; no cook authorization changes',
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', required=True)
    parser.add_argument('--destination', required=True)
    args = parser.parse_args()
    print(json.dumps(generate(args.engine, args.destination), indent=2))
