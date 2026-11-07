"""Exercise DXC includes and diagnostics in long experiment directories."""

import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from cyshaderforge.backend import dxc_path, find_spirv_dxc


def invoke(parameters):
    worker = Path(__file__).parents[1] / 'cyshaderforge/compile_worker.py'
    return subprocess.run(
        [sys.executable, str(worker)],
        input=json.dumps({'parameters': parameters}),
        text=True,
        encoding='utf8',
        capture_output=True,
        check=True,
    )


@pytest.mark.skipif(os.name != 'nt', reason='Win32 current-directory regression')
def test_deep_experiment_compiles_quoted_source_relative_include(tmp_path):
    try:
        compiler = find_spirv_dxc()
    except Exception:
        pytest.skip('DXC not installed')
    folder = tmp_path
    while len(str(folder)) < 300:
        folder /= 'experiment-source-directory'
    folder.mkdir(parents=True)
    (folder / 'value.hlsli').write_text('static const uint value=17;')
    (folder / 'shader.hlsl').write_text(
        '#include "value.hlsli"\nRWStructuredBuffer<uint> Out:register(u0);\n[numthreads(1,1,1)]void main(){Out[0]=value;}'
    )
    artifact = folder / 'shader.spv'
    result = json.loads(
        invoke(
            {
                'cwd': dxc_path(folder),
                'command': [
                    str(compiler),
                    dxc_path(folder / 'shader.hlsl'),
                    '-E',
                    'main',
                    '-T',
                    'cs_6_0',
                    '-spirv',
                    '-Fo',
                    dxc_path(artifact),
                ],
            }
        ).stdout
    )
    assert result['ok'], result['stderr']
    assert artifact.read_bytes()[:4] == b'\x03\x02\x23\x07'


def test_startup_error_is_a_structured_worker_response(tmp_path):
    value = invoke({'cwd': str(tmp_path), 'command': [str(tmp_path / 'missing-compiler.exe')]})
    result = json.loads(value.stdout)
    assert not result['ok'] and result['stderr'] and result['exit_code'] is None
    assert not value.stderr
