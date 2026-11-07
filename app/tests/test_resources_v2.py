import copy
import json
import os
from pathlib import Path
import struct
import pytest
from cyshaderforge.project import ROOT, load_project, materialize, write_json
from cyshaderforge.resources import pack_values, byte_size, subresources
from cyshaderforge.validation import compare_resource
from cyshaderforge.tool import create_runtime
from test_runtime import wait

DEMOS = [
    'structured',
    'vectors',
    'raw',
    'typed',
    'cbuffer',
    'texture-1d',
    'texture-2d',
    'texture-3d',
    'texture-2d-array',
    'sampler',
    'numeric-float16',
    'numeric-uint16',
    'numeric-float64',
    'numeric-uint64',
    'float3',
]


def test_structured_comparison_ignores_padding_but_checks_every_field():
    r = {
        'type': 'structured_buffer',
        'dtype': 'struct',
        'stride': 16,
        'fields': [{'name': 'x', 'dtype': 'float32', 'offset': 0}, {'name': 'flag', 'dtype': 'uint32', 'offset': 8}],
    }
    a = pack_values(r, 2, [{'x': 1.25, 'flag': 5}, {'x': -0.5, 'flag': 7}])
    b = bytearray(a)
    b[4:8] = b'pad!'
    rules = {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'}
    assert compare_resource(a, bytes(b), r, rules)['passed']
    struct.pack_into('<I', b, 24, 8)
    c = compare_resource(a, bytes(b), r, rules)
    assert not c['passed'] and c['fields']['flag']['failed_elements'] == 1


def test_v2_resource_fixture_sizes_layout_and_shader_constraints(tmp_path):
    for name in DEMOS:
        file = ROOT / f'app/demo/resources/{name}/project.vulkan.cysf.json'
        p = load_project(file)
        rs = materialize(p, p['tests'][0], file.parent, tmp_path / name)
        for r in rs:
            if r['kind'] != 'sampler':
                assert Path(r['input']).stat().st_size == byte_size(r, p['tests'][0])
    r = {'type': 'texture', 'format': 'r8_uint', 'dimension': '2d', 'extent': [7, 3, 1], 'layers': 2, 'mip_levels': 3}
    assert sum(s['byte_size'] for s in subresources(r)) == 50


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real GPU test')
@pytest.mark.parametrize('name', DEMOS)
def test_extended_resources_real_gpu_cycle(tmp_path, name):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    file = ROOT / f'app/demo/resources/{name}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('extended resources')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        gpu = {'adapter': adapter, 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}
        baseline = invoke(
            'run',
            {
                'project': str(file),
                **gpu,
                'conditions': 'Extended resource conformance tests; clocks and thermal state uncontrolled',
            },
        )
        v = baseline['report']['variants'][0]
        assert v['result']['validation']['fixture']['oracle']['passed']
        candidate = invoke(
            'propose',
            {
                'experiment': baseline['experiment'],
                'code': (file.parent / 'correct.hlsl').read_text(),
                **gpu,
                'provider': 'resource fixture',
                'changes': 'Identity candidate; no gain claimed',
            },
        )
        assert candidate['report']['variants'][-1]['status'].startswith('valid_')
        if name in ('texture-2d', 'vectors'):
            wrong = (file.parent / 'shader.hlsl').read_text().replace('*2+1', '*2+3')
            assert wrong != (file.parent / 'shader.hlsl').read_text()
            bad = invoke('propose', {'experiment': baseline['experiment'], 'code': wrong, **gpu})
            assert bad['report']['variants'][-1]['status'] == 'rejected_validation'
            assert bad['report']['variants'][-1]['result']['benchmarks'] == {}
        destination = tmp_path / 'export'
        invoke(
            'export',
            {'experiment': baseline['experiment'], 'variant': candidate['variant'], 'destination': str(destination)},
        )
        assert (destination / ('shader.spv' if backend == 'vulkan' else 'shader.dxil')).is_file()
