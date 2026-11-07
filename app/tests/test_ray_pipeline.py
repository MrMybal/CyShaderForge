import copy
import json
import os
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, load_project, materialize
from cyshaderforge.pipeline import RAY_STAGES, validate_pipeline, source_files
from cyshaderforge.tool import create_runtime
from test_runtime import wait


def test_ray_contract(tmp_path):
    file = ROOT / 'app/demo/ray-pipelines/intersection/project.vulkan.cysf.json'
    project = load_project(file)
    assert set(source_files(project)) == {
        'intersection.hlsl',
        'raygeneration.hlsl',
        'miss.hlsl',
        'closesthit.hlsl',
        'common.hlsli',
    }
    for mutation in ('missing', 'profile', 'entry', 'geometry', 'selected-duplicate'):
        q = copy.deepcopy(project)
        if mutation == 'missing':
            q['pipeline']['stages'].pop('miss')
        if mutation == 'profile':
            q['pipeline']['stages']['miss']['profile'] = 'ps_6_0'
        if mutation == 'entry':
            q['pipeline']['stages']['miss']['entry'] = 'CysfHitGroup'
        if mutation == 'geometry':
            q['resources'][0]['geometry'] = 'triangles'
        if mutation == 'selected-duplicate':
            q['pipeline']['stages']['intersection'] = q['source']
        with pytest.raises(ValueError):
            validate_pipeline(q)
    case = copy.deepcopy(project['tests'][0])
    case['buffers']['Scene']['values'][0][0] = 99
    with pytest.raises(ValueError, match='AABB minimum exceeds maximum'):
        materialize(project, case, file.parent, tmp_path / 'invalid-aabb')


def test_every_ray_fixture():
    for stage in RAY_STAGES:
        for backend in ('d3d12', 'vulkan'):
            p = load_project(ROOT / f'app/demo/ray-pipelines/{stage}/project.{backend}.cysf.json')
            assert p['source']['stage'] == stage and len(p['tests']) == 6


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit GPU replay test')
@pytest.mark.parametrize('stage', RAY_STAGES)
def test_real_ray_cycle(tmp_path, stage):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    file = ROOT / f'app/demo/ray-pipelines/{stage}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('ray replay')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': adapter, 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}

        def invoke(op, params):
            job = wait(runtime, actor, runtime.submit(actor, session, op, params))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        original = invoke(
            'run',
            {
                'project': str(file),
                **gpu,
                'conditions': 'Ray conformance; stock clocks, uncontrolled thermal/background load; no gain claim',
            },
        )
        baseline = original['report']['variants'][0]
        assert baseline['status'] == 'baseline' and len(baseline['result']['validation']) == 6
        assert all(v['oracle']['passed'] for v in baseline['result']['validation'].values())
        good = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                **gpu,
                'provider': 'controlled equivalent fixture',
                'code': (file.parent / 'correct.hlsl').read_text(encoding='utf8'),
            },
        )
        assert good['report']['variants'][-1]['status'].startswith('valid_')
        equivalent = good['report']['variants'][-1]
        assert equivalent['result']['binary_identical_to_reference']
        assert equivalent['status'] != 'valid_improved'
        assert all(
            b['binary_identical'] and b['gain_fraction'] is None and not b['improved']
            for b in equivalent['result']['benchmarks'].values()
        )
        bad = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                **gpu,
                'code': (file.parent / 'incorrect.hlsl').read_text(encoding='utf8'),
            },
        )
        rejected = bad['report']['variants'][-1]
        assert rejected['status'] == 'rejected_validation', rejected
        assert rejected['result']['benchmarks'] == {}
        exported = invoke(
            'export',
            {'experiment': original['experiment'], 'variant': good['variant'], 'destination': str(tmp_path / 'export')},
        )
        root = tmp_path / 'export'
        report = json.loads((root / 'report.json').read_text(encoding='utf8'))
        kinds = set(report['project']['pipeline']['stages']) | {stage}
        assert len(list((root / 'pipeline').glob('*'))) == len(kinds)
        measurements = list((root / 'experiment').glob('variants/*/benchmark/**/measurement.json'))
        assert measurements
        for file in measurements:
            m = json.loads(file.read_text(encoding='utf8'))
            assert m['validation']['passed'] and not m.get('validation_errors', [])
            assert m['dispatch_kind'] == 'rays' and m['threads'] == [0, 0, 0] and m['groups'] == [5, 3, 5]
            assert set(m['ray_stages']) == kinds and len(m['samples_us']) == 7
            assert m['shader_tables']['callable_records'] == (1 if stage in ('anyhit', 'callable') else 0)
            assert m['shader_tables']['hit_group'] == ('procedural' if stage == 'intersection' else 'triangles')
            if backend == 'vulkan':
                assert m['validation_layer'] == gpu['debug']
        (tmp_path / 'qualification.json').write_text(
            json.dumps(
                {
                    'backend': backend,
                    'adapter': adapter,
                    'stage': stage,
                    'experiment': original['experiment'],
                    'export': str(root),
                    'statuses': [v['status'] for v in bad['report']['variants']],
                    'case_ids': list(baseline['result']['validation']),
                    'measurement_count': len(measurements),
                },
                indent=2,
            ),
            encoding='utf8',
        )


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit GPU replay test')
def test_ray_module_stage_mismatch(tmp_path):
    import shutil
    from cyshaderforge.project import write_json

    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    folder = tmp_path / 'project'
    shutil.copytree(ROOT / 'app/demo/ray-pipelines/miss', folder)
    file = folder / f'project.{backend}.cysf.json'
    project = load_project(file)
    project['tests'] = project['tests'][:1]
    project['benchmark']['cases'] = [project['tests'][0]['id']]
    write_json(file, project)
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('ray ABI')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')), 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}

        def invoke(op, params):
            job = wait(runtime, actor, runtime.submit(actor, session, op, params))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        original = invoke('run', {'project': str(file), **gpu})
        code = (folder / 'miss.hlsl').read_text(encoding='utf8').replace('[shader("miss")]', '[shader("callable")]')
        bad = invoke('propose', {'experiment': original['experiment'], 'code': code, **gpu})['report']['variants'][-1]
        assert bad['status'] == 'rejected_error' and bad['result']['benchmarks'] == {}
        assert 'stage' in bad['reason'] or 'entry' in bad['reason'], bad['reason']
