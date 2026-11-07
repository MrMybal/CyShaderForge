import copy
import json
import os
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, load_project, materialize, write_json
from cyshaderforge.resources import validate_bindings, validate_resource
from cyshaderforge.tool import create_runtime
from test_runtime import wait


def test_bounded_descriptor_contract():
    p = load_project(ROOT / 'app/demo/advanced/descriptor-buffers/project.vulkan.cysf.json')
    for mutate in ('missing', 'duplicate', 'size', 'layout', 'overlap', 'out-of-bounds'):
        rr = copy.deepcopy(p['resources'])
        if mutate == 'missing':
            rr.pop(0)
        if mutate == 'duplicate':
            rr[1]['descriptor_array']['index'] = 0
        if mutate == 'size':
            rr[0]['descriptor_array']['size'] = 4
        if mutate == 'layout':
            rr[0]['components'] = 2
        if mutate == 'overlap':
            rr.append(
                {
                    'name': 'Other',
                    'kind': 'srv',
                    'type': 'structured_buffer',
                    'dtype': 'uint32',
                    'register': 1,
                    'space': 1,
                }
            )
        if mutate == 'out-of-bounds':
            rr[0]['descriptor_array']['index'] = 3
        with pytest.raises(ValueError):
            validate_bindings(rr)


def test_sequence_and_ray_contract(tmp_path):
    file = ROOT / 'app/demo/advanced/sequence-buffer/project.d3d12.cysf.json'
    p = load_project(file)
    from cyshaderforge.pipeline import validate_pipeline

    for mutate in ('duplicate', 'missing-selected', 'selected-source', 'non-compute', 'both-domains'):
        q = copy.deepcopy(p)
        passes = q['pipeline']['passes']
        if mutate == 'duplicate':
            passes[1]['name'] = passes[0]['name']
        if mutate == 'missing-selected':
            q['pipeline']['selected_pass'] = 'absent'
        if mutate == 'selected-source':
            passes[0]['source'] = q['source']
        if mutate == 'non-compute':
            passes[1]['source']['profile'] = 'ps_6_0'
        if mutate == 'both-domains':
            passes[0].update(groups=[1, 1, 1], elements=[1, 1, 1])
        with pytest.raises(ValueError):
            validate_pipeline(q)
    scene = load_project(ROOT / 'app/demo/advanced/ray-query/project.vulkan.cysf.json')['resources'][0]
    for mutate in ('singular', 'nonfinite', 'triangles', 'uav'):
        q = copy.deepcopy(scene)
        if mutate == 'singular':
            q['instances'][0]['transform'][0] = 0
        if mutate == 'nonfinite':
            q['instances'][0]['transform'][0] = float('nan')
        if mutate == 'triangles':
            q['count'] = 4
        if mutate == 'uav':
            q['kind'] = 'uav'
        with pytest.raises(ValueError):
            validate_resource(q)
    file = ROOT / 'app/demo/advanced/ray-query/project.vulkan.cysf.json'
    p = load_project(file)
    case = copy.deepcopy(p['tests'][0])
    case['buffers']['Scene']['values'][0][0] = float('nan')
    with pytest.raises(ValueError, match='vertices must be finite'):
        materialize(p, case, file.parent, tmp_path / 'nonfinite-geometry')


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit GPU replay test')
@pytest.mark.parametrize(
    'name', ['descriptor-buffers', 'descriptor-textures', 'sequence-buffer', 'sequence-texture', 'ray-query']
)
def test_advanced_real_cycle(tmp_path, name):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    file = ROOT / f'app/demo/advanced/{name}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('advanced replay')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')), 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}

        def invoke(op, params):
            job = wait(runtime, actor, runtime.submit(actor, session, op, params))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        baseline = invoke(
            'run',
            {
                'project': str(file),
                **gpu,
                'conditions': 'Conformance replay; clocks and thermal state uncontrolled; no gain claim',
            },
        )
        v = baseline['report']['variants'][0]
        assert v['status'] == 'baseline', v
        assert all(c['oracle']['passed'] for c in v['result']['validation'].values())
        candidate = invoke(
            'propose',
            {
                'experiment': baseline['experiment'],
                'code': (file.parent / 'correct.hlsl').read_text(encoding='utf8'),
                **gpu,
                'provider': 'controlled fixture',
            },
        )
        assert candidate['report']['variants'][-1]['status'].startswith('valid_')
        bad = invoke(
            'propose',
            {
                'experiment': baseline['experiment'],
                'code': (file.parent / 'incorrect.hlsl').read_text(encoding='utf8'),
                **gpu,
            },
        )
        assert bad['report']['variants'][-1]['status'] == 'rejected_validation', bad['report']['variants'][-1]
        assert bad['report']['variants'][-1]['result']['benchmarks'] == {}
        if name.startswith('descriptor-'):
            incompatible = (file.parent / 'shader.hlsl').read_text(encoding='utf8').replace('Inputs[3]', 'Inputs[4]')
            bad_contract = invoke('propose', {'experiment': baseline['experiment'], 'code': incompatible, **gpu})
            assert bad_contract['report']['variants'][-1]['status'] == 'rejected_error'
            assert bad_contract['report']['variants'][-1]['result']['benchmarks'] == {}
        invoke(
            'export',
            {
                'experiment': baseline['experiment'],
                'variant': candidate['variant'],
                'destination': str(tmp_path / 'export'),
            },
        )
        assert (tmp_path / 'export' / ('shader.spv' if backend == 'vulkan' else 'shader.dxil')).is_file()
        for measurement in (tmp_path / 'export/experiment').glob('variants/*/benchmark/**/measurement.json'):
            measured = json.loads(measurement.read_text(encoding='utf8'))
            assert not measured.get('validation_errors', [])
            assert measured['validation']['passed']
            if name.startswith('sequence-'):
                assert measured['pass_count'] == 3 and set(measured['pass_samples_us']) == {
                    'prepare',
                    'adjust',
                    'finish',
                }
                assert measured['pass_groups']['adjust'] == [9, 1, 1] and measured['pass_groups']['finish'] == [
                    17,
                    1,
                    1,
                ]
                assert measured['pass_threads']['adjust'] == [32, 1, 1] and measured['pass_threads']['finish'] == [
                    16,
                    1,
                    1,
                ]
                assert all(len(s) == len(measured['samples_us']) for s in measured['pass_samples_us'].values())
                assert set(measured['pass_statistics']) == set(measured['pass_samples_us'])
                assert len(list((tmp_path / 'export/pipeline').glob('*'))) == 3
            if name == 'ray-query':
                scene = measured['acceleration_structures'][0]
                assert scene['triangles'] == 2 and scene['instances'] == 3
