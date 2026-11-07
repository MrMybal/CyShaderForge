import json
import os
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT, load_project
from cyshaderforge.pipeline import source_files, output_resources
from cyshaderforge.tool import create_runtime
from test_runtime import wait

SCENES = ['pixel', 'vertex', 'geometry', 'hull', 'domain', 'textured', 'indexed']
from scripts.make_raster_state_demo import SCENES as STATE_SCENES

SCENES += STATE_SCENES


def test_raster_projects_describe_all_stages_and_observable_target():
    for name in SCENES:
        p = load_project(ROOT / f'app/demo/graphics/{name}/project.vulkan.cysf.json')
        assert p['source']['file'] in source_files(p)
        assert 'vertex.hlsl' in source_files(p) and 'pixel.hlsl' in source_files(p)
        assert output_resources(p)[0]['name'] == 'Frame'


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real raster GPU test')
@pytest.mark.parametrize('scene', SCENES)
def test_real_offscreen_shader_pipeline_validation_export(tmp_path, scene):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    file = ROOT / f'app/demo/graphics/{scene}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('raster fixture')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        gpu = {
            'adapter': adapter,
            'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1',
            'execution_target': os.getenv('CYSF_EXECUTION_TARGET', 'desktop'),
            'android_device': os.getenv('CYSF_ANDROID_DEVICE', ''),
        }
        original = invoke(
            'run',
            {
                'project': str(file),
                **gpu,
                'conditions': 'Offscreen raster conformance; uncontrolled clocks/thermals; no game frame performance claim',
            },
        )
        baseline = original['report']['variants'][0]
        context = invoke('prepare', {'experiment': original['experiment'], 'strategy': 'loop_unroll'})
        assert 'vertex.hlsl' in context['prompt']['dependencies'] or scene == 'vertex' or scene == 'indexed'
        assert context['prompt']['selected_stage'] in ('pixel', 'vertex', 'geometry', 'hull', 'domain')
        assert baseline['result']['validation']['frame']['oracle']['passed']
        assert baseline['result']['validation']['frame']['threads'] == []
        candidate = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                'code': (file.parent / 'correct.hlsl').read_text(),
                **gpu,
                'changes': 'Identity fixture; no speedup claim',
            },
        )
        assert candidate['report']['variants'][-1]['status'].startswith('valid_')
        if scene == 'pixel':
            bad = invoke(
                'propose',
                {
                    'experiment': original['experiment'],
                    'code': (file.parent / 'pixel.hlsl').read_text().replace('.25,.5,.75,1', '.5,.5,.75,1'),
                    **gpu,
                },
            )
            assert bad['report']['variants'][-1]['status'] == 'rejected_validation'
            assert not bad['report']['variants'][-1]['result']['benchmarks']
        if scene in ('mrt', 'depth-export'):
            bad = invoke(
                'propose',
                {
                    'experiment': original['experiment'],
                    'code': (file.parent / 'incorrect.hlsl').read_text(encoding='utf8'),
                    **gpu,
                },
            )
            rejected = bad['report']['variants'][-1]
            assert rejected['status'] == 'rejected_validation' and not rejected['result']['benchmarks']
            failed = rejected['result']['validation']['frame']
            assert not failed['passed']
        destination = tmp_path / 'export'
        invoke(
            'export',
            {'experiment': original['experiment'], 'variant': candidate['variant'], 'destination': str(destination)},
        )
        extension = 'spv' if backend == 'vulkan' else 'dxil'
        assert (destination / f'pipeline/vertex.{extension}').is_file()
        assert (destination / f'pipeline/pixel.{extension}').is_file()
        assert (destination / 'experiment/variants' / candidate['variant'] / 'source/vertex.hlsl').is_file()


def test_raster_state_contract_rejects_ambiguous_or_unobservable_layouts(tmp_path):
    import copy
    from cyshaderforge.pipeline import validate_pipeline

    project = load_project(ROOT / 'app/demo/graphics/mrt/project.vulkan.cysf.json')
    for modify, reason in [
        (lambda p: p['pipeline']['targets'][1].update(name='Frame'), 'name conflicts'),
        (lambda p: p['pipeline']['targets'][1].update(extent=[17, 8]), 'identical extents'),
        (lambda p: p['pipeline']['targets'][-1].update(blend={'enable': True}), 'cannot enable blending'),
        (
            lambda p: p['pipeline'].update(samples=4, depth_stencil={'format': 'd32_float', 'depth_output': 'Depth'}),
            'Multisampled depth',
        ),
        (
            lambda p: p['pipeline'].update(depth_stencil={'format': 'd32_float', 'stencil_test': True}),
            'Stencil requires',
        ),
    ]:
        invalid = copy.deepcopy(project)
        modify(invalid)
        with pytest.raises(ValueError, match=reason):
            validate_pipeline(invalid)


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real raster GPU test')
def test_raster_rejects_unrepresented_outputs(tmp_path):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('raster contract')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        gpu = {'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')), 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}
        original = invoke('run', {'project': str(ROOT / f'app/demo/graphics/pixel/project.{backend}.cysf.json'), **gpu})
        for code, reason in [
            (
                'struct O { float4 a:SV_Target0; float4 b:SV_Target1; }; O main() { O o; o.a=1; o.b=0; return o; }',
                'Multiple render targets',
            ),
            (
                'struct O { float4 a:SV_Target0; float d:SV_Depth; }; O main() { O o; o.a=1; o.d=.5; return o; }',
                'Depth/stencil',
            ),
        ]:
            result = invoke('propose', {'experiment': original['experiment'], 'code': code, **gpu})
            record = result['report']['variants'][-1]
            assert (
                record['status'] == 'rejected_error'
                and reason in record['reason']
                and not record['result']['benchmarks']
            )
