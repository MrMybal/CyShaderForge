"""SPIR-V contract checks; hardware cases remain explicitly opt-in."""

import json
import os
from pathlib import Path
import struct
import subprocess
import pytest
from cyshaderforge.backend import find_spirv_dxc
from cyshaderforge.vulkan_backend import vulkan_worker_path

pytestmark = pytest.mark.vulkan


@pytest.fixture
def compile_spirv(tmp_path):
    try:
        compiler = find_spirv_dxc()
        worker = vulkan_worker_path()
    except Exception as exc:
        pytest.skip(str(exc))
    counter = 0

    def compile(code, resources=None):
        nonlocal counter
        counter += 1
        source = tmp_path / f'{counter}.hlsl'
        artifact = tmp_path / f'{counter}.spv'
        source.write_text(code)
        args = [
            str(compiler),
            str(source),
            '-E',
            'main',
            '-T',
            'cs_6_0',
            '-Fo',
            str(artifact),
            '-spirv',
            '-fspv-target-env=vulkan1.2',
            '-fvk-t-shift',
            '0',
            '0',
            '-fvk-u-shift',
            '32',
            '0',
            '-fvk-b-shift',
            '64',
            '0',
            '-Gis',
        ]
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        request = {
            'spirv': str(artifact),
            'entry': 'main',
            'constants': [64, 0, 0, 0],
            'debug': os.getenv('CYSF_VULKAN_VALIDATION_TEST') == '1',
            'resources': resources
            or [
                {'name': 'Input', 'kind': 'srv', 'register': 3, 'dtype': 'uint32'},
                {'name': 'Output', 'kind': 'uav', 'register': 5, 'dtype': 'uint32'},
            ],
        }

        def invoke(**overrides):
            p = subprocess.run(
                [str(worker)],
                input=json.dumps({'parameters': {**request, 'operation': 'reflect', **overrides}}),
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert p.returncode == 0, p.stderr
            return json.loads(p.stdout)

        return request, invoke

    return compile


SCALAR = '''StructuredBuffer<uint> Input : register(t3);
RWStructuredBuffer<uint> Output : register(u5);
cbuffer Params : register(b0) { uint Count; uint A; uint B; uint C; };
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<Count) Output[id.x]=Input[id.x]+1; }'''


def test_spirv_binding_spaces_types_and_constants(compile_spirv):
    request, invoke = compile_spirv(SCALAR)
    response = invoke()
    assert response['ok'], response
    assert response['reflection']['threads'] == [64, 1, 1]
    assert {b['binding'] for b in response['reflection']['bindings']} == {3, 37, 64}
    resources = [{**r, 'dtype': 'float32'} for r in request['resources']]
    assert 'dtype' in invoke(resources=resources)['error']
    assert 'cbuffer' in invoke(constants=[])['error']
    assert 'entry' in invoke(entry='missing')['error']
    assert 'Undeclared' in invoke(resources=[{**r, 'register': 0} for r in request['resources']])['error']


def test_spirv_shared_memory_reflection(compile_spirv):
    code = (
        SCALAR[: SCALAR.index('[numthreads')]
        + '''groupshared uint Tile[64];
    [numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID,uint lane:SV_GroupIndex) {
      Tile[lane]=Input[id.x]; GroupMemoryBarrierWithGroupSync(); Output[id.x]=Tile[(lane+1)%64];
    }'''
    )
    _, invoke = compile_spirv(code)
    response = invoke()
    assert response['ok'], response
    assert response['reflection']['shared_memory_bytes'] == 256


def test_spirv_rejects_push_constants_and_textures(compile_spirv):
    code = SCALAR.replace(
        'cbuffer Params : register(b0) { uint Count; uint A; uint B; uint C; };',
        'struct Params { uint Count; uint A; uint B; uint C; }; [[vk::push_constant]] ConstantBuffer<Params> PC;',
    ).replace('id.x<Count', 'id.x<PC.Count')
    _, invoke = compile_spirv(code)
    assert 'Push/specialization' in invoke()['error']
    _, invoke = compile_spirv(
        SCALAR.replace('StructuredBuffer<uint> Input', 'Texture1D<uint> Input').replace(
            'Input[id.x]', 'Input.Load(int2(id.x,0))'
        )
    )
    assert 'structured/raw buffer descriptor' in invoke()['error']


def test_spirv_rejects_invalid_container(compile_spirv, tmp_path):
    _, invoke = compile_spirv(SCALAR)
    invalid = tmp_path / 'invalid.spv'
    invalid.write_bytes(b'not spirv')
    assert not invoke(spirv=str(invalid))['ok']


@pytest.mark.gpu
@pytest.mark.skipif(
    os.getenv('CYSF_GPU_TEST') != '1' or os.getenv('CYSF_TEST_BACKEND') != 'vulkan',
    reason='Explicit Vulkan hardware test',
)
@pytest.mark.parametrize('strategy', ['shared', 'wave'])
def test_vulkan_shared_memory_execution_limits_and_reset(compile_spirv, tmp_path, strategy):
    body = '''groupshared uint Tile[64];
    [numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID,uint lane:SV_GroupIndex) {
      Tile[lane]=Input[id.x]; GroupMemoryBarrierWithGroupSync(); Output[id.x]+=Tile[(lane+1)%64];
    }'''
    if strategy == 'wave':
        body = '''[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { Output[id.x]+=WaveActiveSum(Input[id.x]); }'''
    code = SCALAR[: SCALAR.index('[numthreads')] + body
    request, invoke = compile_spirv(code)
    input = tmp_path / 'input.bin'
    input.write_bytes(struct.pack('<64I', *range(64)))
    zeros = tmp_path / 'zeros.bin'
    zeros.write_bytes(bytes(256))
    output = tmp_path / 'output.bin'
    resources = [
        {**request['resources'][0], 'input': str(input)},
        {**request['resources'][1], 'input': str(zeros), 'output': str(output)},
    ]
    response = invoke(
        operation='run',
        resources=resources,
        groups=[1, 1, 1],
        adapter=int(os.getenv('CYSF_TEST_ADAPTER', '0')),
        warmup=2,
        repetitions=5,
    )
    assert response['ok'], response
    expected = list(range(1, 64)) + [0]
    if strategy == 'wave':
        size = min(64, response['hardware']['subgroup_size'])
        expected = [sum(range((lane // size) * size, (lane // size + 1) * size)) for lane in range(64)]
    assert list(struct.unpack('<64I', output.read_bytes())) == expected
    assert len(response['samples_us']) == 5 and all(t > 0 for t in response['samples_us'])
    assert response['reflection']['shared_memory_bytes'] == (256 if strategy == 'shared' else 0)
    bad = invoke(operation='run', groups=[0, 1, 1], adapter=int(os.getenv('CYSF_TEST_ADAPTER', '0')))
    assert not bad['ok'] and 'Dispatch dimension' in bad['error']
    limits = response['hardware']['max_compute_group_count']
    axis = next((i for i, v in enumerate(limits) if v < 4294967295), None)
    if axis is not None:
        groups = [1, 1, 1]
        groups[axis] = limits[axis] + 1
        bad = invoke(operation='run', groups=groups, adapter=int(os.getenv('CYSF_TEST_ADAPTER', '0')))
        assert not bad['ok'] and 'Dispatch dimension' in bad['error']
