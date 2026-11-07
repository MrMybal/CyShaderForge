import copy
import json
import os
from pathlib import Path
import shutil
import pytest
from cyshaderforge.project import ROOT, load_project, write_json
from cyshaderforge.pipeline import validate_pipeline, mesh_pipeline
from cyshaderforge.tool import create_runtime
from scripts.make_mesh_demo import SCENES
from test_runtime import wait


def test_mesh_spirv_primitive_and_payload_interfaces_compile_without_device(tmp_path):
    import struct
    import subprocess
    from cyshaderforge.backend import find_spirv_dxc

    compiler = find_spirv_dxc()

    def instructions(file):
        words = struct.unpack('<' + 'I' * (file.stat().st_size // 4), file.read_bytes())
        at = 5
        while at < len(words):
            n = words[at] >> 16
            yield words[at] & 65535, words[at + 1 : at + n]
            at += n

    for scene, stage, profile in [
        ('mesh-primitive', 'pixel', 'ps_6_5'),
        ('amplification', 'amplification', 'as_6_5'),
        ('amplification', 'mesh', 'ms_6_5'),
    ]:
        out = tmp_path / (scene + stage + '.spv')
        source = ROOT / f'app/demo/mesh/{scene}/{stage}.hlsl'
        command = [
            str(compiler),
            str(source),
            '-T',
            profile,
            '-E',
            'main',
            '-Fo',
            str(out),
            '-HV',
            '2021',
            '-O3',
            '-Gis',
            '-spirv',
            '-fspv-target-env=vulkan1.2',
            '-fspv-extension=SPV_EXT_mesh_shader',
            '-fvk-use-dx-layout',
        ]
        r = subprocess.run(command, capture_output=True, text=True, timeout=30)
        assert r.returncode == 0 and 'warning:' not in r.stderr, r.stderr
        ops = list(instructions(out))
        assert any(op == 17 and args == (5283,) for op, args in ops)
        if stage == 'pixel':
            assert any(op == 71 and args[1:] == (5271,) for op, args in ops)
        else:
            assert any(op == 59 and args[2] == 5402 for op, args in ops)


def test_mesh_project_contract_and_classic_stage_exclusion():
    for scene in SCENES:
        project = load_project(ROOT / f'app/demo/mesh/{scene}/project.vulkan.cysf.json')
        assert mesh_pipeline(project)
    project = load_project(ROOT / 'app/demo/mesh/mesh/project.d3d12.cysf.json')
    for change, reason in [
        (lambda p: p['pipeline']['stages'].update(vertex={'file': 'vertex.hlsl', 'profile': 'vs_6_0'}), 'cannot mix'),
        (lambda p: p['pipeline']['draw'].update(vertex_count=3), 'only mesh_groups'),
        (lambda p: p['pipeline'].update(attributes=[{}]), 'IA vertex/index'),
    ]:
        invalid = copy.deepcopy(project)
        change(invalid)
        with pytest.raises(ValueError, match=reason):
            validate_pipeline(invalid)


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit real mesh/task GPU test')
@pytest.mark.parametrize('scene', SCENES)
def test_real_mesh_pipeline_validation_candidates_export(tmp_path, scene):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    adapter = int(os.getenv('CYSF_TEST_ADAPTER', '0'))
    debug = os.getenv('CYSF_EXTENDED_DEBUG') == '1'
    folder = ROOT / f'app/demo/mesh/{scene}'
    project = folder / f'project.{backend}.cysf.json'
    spec = load_project(project)
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('mesh replay conformance')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, params):
            job = wait(runtime, actor, runtime.submit(actor, session, op, params))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        gpu = {'adapter': adapter, 'debug': debug}
        caps = invoke('capabilities', {'backend': backend, 'adapter': adapter})['capabilities']
        supported = caps['hardware']['graphics_features']
        if not supported.get('mesh') or (scene.startswith('amplification') and not supported.get('amplification')):
            pytest.skip('Selected hardware does not support mesh/task shaders')
        original = invoke(
            'run',
            {
                'project': str(project),
                **gpu,
                'conditions': 'Mesh conformance; CPU oracles; clocks, thermal/power state and external loads uncontrolled. No speedup claim.',
            },
        )
        baseline = original['report']['variants'][0]
        cases = baseline['result']['validation']
        assert set(cases) == {c['id'] for c in spec['tests']}
        assert all(
            c['passed']
            and c['oracle']['passed']
            and c['threads'] == [32, 1, 1]
            and c['groups'] == spec['pipeline']['draw']['mesh_groups']
            for c in cases.values()
        )
        prepared = invoke('prepare', {'experiment': original['experiment'], 'strategy': 'thread_groups'})['prompt']
        assert prepared['selected_stage'] in ('mesh', 'amplification') and prepared['hardware']['mesh_limits']
        candidate = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                'code': (folder / 'correct.hlsl').read_text(encoding='utf8'),
                **gpu,
                'changes': 'Conformance candidate: numthreads 32 to 16; gain not assumed',
            },
        )
        record = next(v for v in candidate['report']['variants'] if v['id'] == candidate['variant'])
        assert record['status'].startswith('valid_')
        assert all(
            c['threads'] == [16, 1, 1] and c['oracle']['passed'] for c in record['result']['validation'].values()
        )
        if record['result']['benchmarks']['normal'].get('comparable') is False:
            ranking = next(r for r in candidate['report']['rankings'] if r['variant'] == record['id'])
            assert ranking['minimum_case_gain'] is None and ranking['performance_comparable'] is False
        if scene != 'mesh-empty':
            incorrect = invoke(
                'propose',
                {
                    'experiment': original['experiment'],
                    'code': (folder / 'incorrect.hlsl').read_text(encoding='utf8'),
                    **gpu,
                },
            )
            bad = incorrect['report']['variants'][-1]
            assert bad['status'] == 'rejected_validation' and not bad['result']['benchmarks']
        if scene == 'amplification':
            code = (
                (folder / 'amplification.hlsl')
                .read_text(encoding='utf8')
                .replace(
                    'groupshared Payload payload;',
                    'struct WrongPayload { uint4 rgba; uint base; uint extra; }; groupshared WrongPayload payload;',
                )
            )
            incompatible = invoke('propose', {'experiment': original['experiment'], 'code': code, **gpu})['report'][
                'variants'
            ][-1]
            assert incompatible['status'] == 'rejected_error' and not incompatible['result']['benchmarks']
        invoke(
            'export',
            {
                'experiment': original['experiment'],
                'variant': candidate['variant'],
                'destination': str(tmp_path / 'export'),
            },
        )
        extension = 'spv' if backend == 'vulkan' else 'dxil'
        assert (tmp_path / f'export/pipeline/mesh.{extension}').is_file()
        assert (tmp_path / f'export/pipeline/pixel.{extension}').is_file()
        if scene.startswith('amplification'):
            assert (tmp_path / f'export/pipeline/amplification.{extension}').is_file()


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit mesh limit/constraint GPU test')
def test_mesh_refuses_excessive_dispatch_and_forbidden_thread_change(tmp_path):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    folder = tmp_path / 'project'
    shutil.copytree(ROOT / 'app/demo/mesh/mesh', folder)
    file = folder / f'project.{backend}.cysf.json'
    project = load_project(file)
    project['constraints']['allow_thread_group_change'] = False
    write_json(file, project)
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('mesh constraints')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')), 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}

        def job(op, params):
            return wait(runtime, actor, runtime.submit(actor, session, op, params))

        caps = job('capabilities', {'backend': backend, 'adapter': gpu['adapter']})['outputs']['capabilities']
        if not caps['hardware']['graphics_features'].get('mesh'):
            pytest.skip('Mesh hardware unavailable')
        original = job('run', {'project': str(file), **gpu})
        assert original['state'] == 'Completed', original.get('error')
        candidate = job(
            'propose',
            {
                'experiment': original['outputs']['experiment'],
                'code': (folder / 'correct.hlsl').read_text(encoding='utf8'),
                **gpu,
            },
        )
        assert candidate['state'] == 'Completed', candidate.get('error')
        rejected = candidate['outputs']['report']['variants'][-1]
        assert rejected['status'] == 'rejected_validation' and not rejected['result']['benchmarks']
        project['pipeline']['draw']['mesh_groups'] = [65536, 65536, 1]
        write_json(file, project)
        failed = job('run', {'project': str(file), **gpu})
        assert failed['state'] == 'Failed' and failed['error']['code'] == 'BaselineFailed'
        assert 'group' in failed['error']['message'].lower()


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit mesh output allocation/payload test')
def test_mesh_rejects_invalid_output_allocation_and_unbound_payload(tmp_path):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    folder = ROOT / 'app/demo/mesh/mesh'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('mesh output bounds')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        gpu = {'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')), 'debug': os.getenv('CYSF_EXTENDED_DEBUG') == '1'}

        def invoke(op, p):
            job = wait(runtime, actor, runtime.submit(actor, session, op, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        caps = invoke('capabilities', {'backend': backend, 'adapter': gpu['adapter']})['capabilities']
        if not caps['hardware']['graphics_features'].get('mesh'):
            pytest.skip('Mesh hardware unavailable')
        original = invoke('run', {'project': str(folder / f'project.{backend}.cysf.json'), **gpu})
        fields = ''.join(f' float4 f{i}:TEXCOORD{i};' for i in range(29))
        writes = ''.join(f' vertices[t].f{i}=1;' for i in range(29))
        large = '''#include "common.hlsli"
struct Large { float4 position:SV_Position; float4 color:COLOR0; FIELDS };
[outputtopology("triangle")][numthreads(32,1,1)]
void main(uint t:SV_GroupIndex,out vertices Large vertices[66],out indices uint3 triangles[1]) {
 SetMeshOutputCounts(3,1); float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
 if(t<3) { vertices[t].position=float4(positions[t],0,1); vertices[t].color=asfloat(Rgba); WRITES }
 if(t==0) triangles[0]=uint3(0,1,2);
}'''.replace('FIELDS', fields).replace('WRITES', writes)
        # Logical vertex bytes=66*496=32736; hardware allocation granularity
        # makes it exceed 32768 on both qualification devices. DXIL also rejects it.
        unbound = (
            (folder / 'mesh.hlsl')
            .read_text(encoding='utf8')
            .replace('uint t:SV_GroupIndex,', 'uint t:SV_GroupIndex,in payload Payload payload,')
            .replace('asfloat(Rgba)', 'asfloat(payload.rgba)')
        )
        codes = [large, unbound]
        if backend == 'vulkan':
            # Scalar attributes still occupy locations. Natural struct bytes
            # alone undercount this valid HLSL interface's Vulkan allocation.
            scalar_fields = ''.join(f' float s{i}:TEXCOORD{i};' for i in range(21))
            scalar_writes = ''.join(f' vertices[t].s{i}=1;' for i in range(21))
            codes.append(large.replace(fields, scalar_fields).replace(writes, scalar_writes))
        for code in codes:
            response = invoke('propose', {'experiment': original['experiment'], 'code': code, **gpu})
            rejected = response['report']['variants'][-1]
            assert rejected['status'] == 'rejected_error' and not rejected['result']['benchmarks'], rejected['reason']
        invoke('export', {'experiment': original['experiment'], 'destination': str(tmp_path / 'export')})
