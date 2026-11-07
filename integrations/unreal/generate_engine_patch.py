"""Generate a reviewable, version-checked patch. Never modify the installed engine."""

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
    base = 'Engine/Source/Runtime/RenderCore/'
    core = base + 'Private/ShaderCore.cpp'
    shader = base + 'Private/Shader.cpp'
    header = base + 'Public/CyShaderForgeHooks.h'
    inputs = {
        core: (engine / core).read_text(encoding='utf-8-sig'),
        shader: (engine / shader).read_text(encoding='utf-8-sig'),
    }
    outputs = {k: v for k, v in inputs.items()}
    definitions = '\nnamespace CysfEngine {\nFPreprocessed& Preprocessed() { static FPreprocessed Event; return Event; }\nFShaderMapKey& ShaderMapKey() { static FShaderMapKey Event; return Event; }\n}\n'
    anchor = 'class FInternalShaderCompilerFunctions\n'
    if outputs[core].count(anchor) != 1:
        raise ValueError('ShaderCore compiler anchor changed')
    outputs[core] = outputs[core].replace(anchor, definitions + '\n' + anchor)
    anchor = 'class FInternalShaderCompilerFunctions\n{\npublic:\n'
    if outputs[core].count(anchor) != 1:
        raise ValueError('Internal compiler friend-class anchor changed')
    helper = (Path(__file__).parent / 'EngineExtension/FinalizeCaptured.inl').read_text(encoding='utf8')
    helper = helper.replace(
        '// CYSF_SECONDARY_POSTPROCESS',
        'if (Job.SecondaryPreprocessOutput.IsValid()) Finalize(*Job.SecondaryPreprocessOutput);'
        if version['MinorVersion'] >= 7
        else '',
    )
    outputs[core] = outputs[core].replace(anchor, anchor + helper + '\n', 1)
    anchor = 'bool PreprocessShader(FShaderCommonCompileJob* Job)\n'
    if outputs[core].count(anchor) != 1:
        raise ValueError('Public preprocess wrapper anchor changed')
    outputs[core] = outputs[core].replace(
        anchor,
        'void CysfEngine::FinalizeCaptured(FShaderCompileJob& Job) { FInternalShaderCompilerFunctions::CysfFinalizeCaptured(Job); }\n\n'
        + anchor,
        1,
    )
    anchor = (
        '\t\tif (Job.PreprocessOutput.bSucceeded)\n\t\t{\n\t\t\tif (!Job.Input.Environment.CompilerFlags.Contains(CFLAG_DisableSourceStripping))'
        if version['MinorVersion'] <= 6
        else '\t\tbool bSucceeded = true;\n\n\t\tauto PostPreprocessFunc'
    )
    if outputs[core].count(anchor) != 1:
        raise ValueError('Preprocess-before-strip anchor changed')
    outputs[core] = outputs[core].replace(
        anchor, '\t\tif (Job.PreprocessOutput.bSucceeded) CysfEngine::Preprocessed().Broadcast(Job);\n\n' + anchor
    )
    anchor = 'void ShaderMapAppendKey(EShaderPlatform Platform, FShaderKeyGenerator& KeyGen)\n{\n'
    if outputs[shader].count(anchor) != 1:
        raise ValueError('Shader map cache-key anchor changed')
    outputs[shader] = outputs[shader].replace(
        anchor,
        anchor
        + '\tFString CysfKey; CysfEngine::ShaderMapKey().Broadcast(CysfKey);\n\tif (!CysfKey.IsEmpty()) { KeyGen.AppendSeparator(); KeyGen.Append(CysfKey); }\n',
    )
    for key, primary in ((core, 'ShaderCore.h'), (shader, 'Shader.h')):
        anchor = '#include "' + primary + '"\n'
        if outputs[key].count(anchor) != 1:
            raise ValueError('Primary RenderCore include anchor changed')
        outputs[key] = outputs[key].replace(anchor, anchor + '#include "CyShaderForgeHooks.h"\n', 1)
    outputs[header] = (Path(__file__).parent / 'EngineExtension/CyShaderForgeHooks.h').read_text(encoding='utf8')
    patch = ''.join(
        ''.join(
            difflib.unified_diff(
                inputs.get(k, '').splitlines(True),
                v.splitlines(True),
                fromfile='a/' + k if k in inputs else '/dev/null',
                tofile='b/' + k,
            )
        )
        for k, v in outputs.items()
    )
    if destination.exists():
        raise ValueError('Choose a new patch output')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(patch, encoding='utf8', newline='')
    return {'engine': version, 'patch': str(destination), 'installed_engine_modified': False}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--engine', required=True)
    p.add_argument('--destination', required=True)
    a = p.parse_args()
    print(json.dumps(generate(a.engine, a.destination), indent=2))
