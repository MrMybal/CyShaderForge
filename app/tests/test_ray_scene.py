import copy
import json
import os
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, load_project, materialize
from cyshaderforge.ray_contract import layout, validate_indices
from cyshaderforge.pipeline import source_files
from cyshaderforge.tool import create_runtime
from test_runtime import wait
from scripts.make_ray_scene_demo import SCENES


def test_ray_scene_contract(tmp_path):
    file = ROOT / 'app/demo/ray-scenes/record-data/project.vulkan.cysf.json'
    p = load_project(file)
    assert len(source_files(p)) == 8 and len(layout(p)['hit']) == 6
    for mutation in (
        'missing-shader',
        'wrong-stage',
        'unused-shader',
        'missing-group',
        'duplicate-group',
        'bad-offset',
        'local-count',
        'local-overlap',
        'mixed-geometry',
    ):
        q = copy.deepcopy(p)
        pipe = q['pipeline']
        if mutation == 'missing-shader':
            pipe['tables']['miss'][0]['shader'] = 'absent'
        if mutation == 'wrong-stage':
            pipe['tables']['miss'][0]['shader'] = 'closestB'
        if mutation == 'unused-shader':
            pipe['shaders']['unused'] = copy.deepcopy(pipe['shaders']['missA'])
            pipe['shaders']['unused']['entry'] = 'Unused'
        if mutation == 'missing-group':
            pipe['tables']['hit'][0]['group'] = 'absent'
        if mutation == 'duplicate-group':
            pipe['tables']['hit_groups'][1]['name'] = 'surfaceA'
        if mutation == 'bad-offset':
            q['resources'][0]['instances'][0]['sbt_offset'] = 6
        if mutation == 'local-count':
            pipe['tables']['hit'][0]['constants'].pop()
        if mutation == 'local-overlap':
            pipe['local_constants'].update(register=0, space=0)
        if mutation == 'mixed-geometry':
            q['resources'][0]['geometry'] = 'aabbs'
        with pytest.raises(ValueError):
            layout(q)
    for name in SCENES[:2]:
        file = ROOT / f'app/demo/ray-scenes/{name}/project.vulkan.cysf.json'
        p = load_project(file)
        for mutation in ('missing', 'type', 'count', 'aabbs'):
            resources = copy.deepcopy(p['resources'])
            if mutation == 'missing':
                resources[0]['indices'] = 'absent'
            if mutation == 'type':
                resources[-1]['dtype'] = 'float32'
            if mutation == 'count':
                resources[-1]['count'] = 5
            if mutation == 'aabbs':
                resources[0]['geometry'] = 'aabbs'
            with pytest.raises(ValueError):
                validate_indices(resources)
        case = copy.deepcopy(p['tests'][0])
        case['buffers']['Indices']['values'][2] = 4
        with pytest.raises(ValueError, match='outside the supplied buffer'):
            materialize(p, case, file.parent, tmp_path / name)


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit hardware conformance')
@pytest.mark.parametrize('name', SCENES)
def test_real_ray_scene_cycle(tmp_path, name):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    debug = os.getenv('CYSF_EXTENDED_DEBUG') == '1'
    file = ROOT / f'app/demo/ray-scenes/{name}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('ray scene conformance')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': adapter, 'debug': debug}

        def invoke(op, params):
            job = wait(runtime, actor, runtime.submit(actor, session, op, params))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        original = invoke(
            'run',
            {
                'project': str(file),
                **gpu,
                'conditions': 'Conformance only; clocks, power, thermal state and background load uncontrolled; no speedup claim',
            },
        )
        good = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                'code': (file.parent / 'correct.hlsl').read_text(encoding='utf8'),
                **gpu,
                'provider': 'controlled equivalent fixture',
            },
        )
        v = good['report']['variants'][-1]
        assert v['status'].startswith('valid_') and v['status'] != 'valid_improved'
        assert v['result']['binary_identical_to_reference']
        bad = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                'code': (file.parent / 'incorrect.hlsl').read_text(encoding='utf8'),
                **gpu,
            },
        )
        v = bad['report']['variants'][-1]
        assert v['status'] == 'rejected_validation', v
        assert v['result']['benchmarks'] == {}
        if name == 'record-data':
            # Float has the same width as uint, but changes the local record ABI.
            code = (file.parent / 'closestB.hlsl').read_text(encoding='utf8')
            code = code.replace(
                '#include "common.hlsli"',
                (file.parent / 'common.hlsli').read_text(encoding='utf8').replace('uint LocalTag;', 'float LocalTag;'),
            )
            incompatible = invoke('propose', {'experiment': original['experiment'], 'code': code, **gpu})['report'][
                'variants'
            ][-1]
            assert incompatible['status'] == 'rejected_error' and incompatible['result']['benchmarks'] == {}, (
                incompatible
            )
        invoke(
            'export',
            {'experiment': original['experiment'], 'variant': good['variant'], 'destination': str(tmp_path / 'export')},
        )
        report = json.loads((tmp_path / 'export/report.json').read_text(encoding='utf8'))
        selected = next(v for v in report['variants'] if v['id'] == good['variant'])
        assert len(selected['result']['validation']) == (6 if name.startswith('indexed-') else 12)
        assert all(c['passed'] and c['oracle']['passed'] for c in selected['result']['validation'].values())
        assert len(list((tmp_path / 'export/pipeline').glob('*'))) == (3 if name.startswith('indexed-') else 7)
        # The equivalent candidate compiles to the reference program: only the reference is timed.
        assert all(b['skipped'] and b['binary_identical'] for b in selected['result']['benchmarks'].values())
        measurements = list((tmp_path / 'export/experiment').glob('variants/*/benchmark/**/measurement.json'))
        assert len(measurements) == 1
        for file in measurements:
            m = json.loads(file.read_text(encoding='utf8'))
            assert m['validation']['passed'] and not m.get('validation_errors', [])
            assert m['dispatch_kind'] == 'rays' and m['groups'] == [5, 3, 5] and len(m['samples_us']) == 7
            scene = m['acceleration_structures'][0]
            tables = m['shader_tables']
            if name.startswith('indexed-'):
                assert (
                    scene['indexed']
                    and scene['triangles'] == 2
                    and scene['index_count'] == 6
                    and scene['index_dtype'] == name.split('-')[1]
                )
            else:
                assert tables['hit_records'] == 6 and tables['miss_records'] == 2 and tables['callable_records'] == 2
                assert len(tables['layout']['hit_groups']) == 2
            assert tables['local_root_arguments'] == (name == 'record-data')
            assert tables['local_constant_bytes'] == (16 if name == 'record-data' else 0)
            if backend == 'vulkan':
                assert m['validation_layer'] == debug
        (tmp_path / 'qualification.json').write_text(
            json.dumps(
                {
                    'backend': backend,
                    'adapter': adapter,
                    'name': name,
                    'export': str(tmp_path / 'export'),
                    'experiment': original['experiment'],
                    'cases': list(selected['result']['validation']),
                    'statuses': [v['status'] for v in report['variants']],
                },
                indent=2,
            ),
            encoding='utf8',
        )
