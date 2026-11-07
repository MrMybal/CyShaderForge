"""Real cooked mobile BasePass/post-process contribution checks for controlled fixtures.

The sample transformations are qualification controls, not proposed optimizations.
The viewport/geometry preconditions belong to the declared controlled scene.
"""

import argparse
import json
import re
from pathlib import Path
import time
import uuid
from cyshaderforge.project import ROOT, write_json
from cyshaderforge.tool import create_runtime


def variants(source, stage, kind='surface'):
    if kind in ('post_process', 'post_process_uv'):
        if stage == 'pixel':
            anchor = 'OutColor = FullSceneColor;'
            if source.count(anchor) != 1:
                raise ValueError('Controlled mobile post-process pixel anchor changed')
            return (
                source.replace(anchor, 'OutColor = SvPosition.x >= 0.0 ? FullSceneColor : FullSceneColor * 0.25;'),
                source.replace(anchor, anchor + '\nOutColor.rgb *= 0.125;'),
                source.replace(anchor, anchor + '\nOutColor.rgb *= 0.5;'),
            )
        if kind != 'post_process_uv':
            raise ValueError(
                'Use post_process_uv to exercise consumed vertex outputs without leaving fullscreen pixels unwritten'
            )
        anchor = 'DrawRectangle(InPosition, InTexCoord, Output.Position, OutUV);'
        if source.count(anchor) != 1:
            raise ValueError('Controlled mobile post-process vertex anchor changed')
        if kind == 'post_process_uv':
            call = 'GetCustomInterpolators(VertexParameters, CustomizedUVs);'
            size = re.findall(r'\b(?:float|half|min16float)2\s+CustomizedUVs\s*\[\s*(\d+)\s*\]\s*;', source)
            if source.count(call) != 1 or len(size) != 1 or not 1 <= int(size[0]) <= 16:
                raise ValueError('Controlled post-process UV interpolation anchors changed')

            def shifted(delta):
                return source.replace(
                    call,
                    call
                    + '\nfor (int CysfUV=0; CysfUV<'
                    + size[0]
                    + '; ++CysfUV) CustomizedUVs[CysfUV].x += '
                    + delta
                    + ';',
                )

            return (
                source.replace(anchor, anchor + '\nOutput.Position.x += InPosition.x < -16.0 ? 1.0 : 0.0;'),
                shifted('0.25'),
                shifted('0.05'),
            )
    if stage == 'pixel':
        anchor = 'OutColor.a = 0.0;'
        if source.count(anchor) != 1:
            raise ValueError('Controlled mobile pixel shader anchor changed')
        return (
            source.replace('OutColor.a = 0.0;', 'OutColor.a = SvPosition.x >= 0.0 ? 0.0 : 0.25;'),
            source.replace(anchor, anchor + '\nOutColor.rgb *= 0.125;'),
            source.replace(anchor, anchor + '\nOutColor.rgb *= 0.5;'),
        )
    anchor = 'Output.BasePassInterpolants.PixelPosition.w = Output.Position.w;'
    if source.count(anchor) != 1:
        raise ValueError('Controlled mobile vertex shader anchor changed')
    return (
        source.replace(anchor, anchor + '\nOutput.Position.x += Output.Position.w < 0.0 ? 1.0 : 0.0;'),
        source.replace(anchor, anchor + '\nOutput.Position.x += Output.Position.w * 0.25;'),
        source.replace(anchor, anchor + '\nOutput.Position.x += Output.Position.w * 0.05;'),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--engine', required=True)
    p.add_argument('--host-project', required=True)
    p.add_argument('--apk', required=True)
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--stage', choices=['pixel', 'vertex'], default='pixel')
    p.add_argument('--android-device', default='')
    p.add_argument('--kind', choices=['surface', 'lit', 'post_process', 'post_process_uv'], default='surface')
    p.add_argument('--scene-plan', default='')
    p.add_argument('--xr', action='store_true')
    p.add_argument('--shader-type', default='')
    p.add_argument('--vertex-factory', default=None)
    p.add_argument('--permutation', type=int, default=0)
    p.add_argument(
        '--capture', default='', help='Existing audited mobile cook directory (otherwise perform a fresh cook)'
    )
    p.add_argument(
        '--prepare-only', action='store_true', help='Capture and compile controls without running the headset'
    )
    p.add_argument('--resume', action='store_true', help='Reuse matching compiled inputs and verified completed roles')
    a = p.parse_args()
    if a.kind == 'post_process' and a.stage == 'vertex':
        raise ValueError('Choose --kind post_process_uv for controlled post-process vertex qualification')
    dest = a.destination.resolve()
    if a.resume:
        if not (dest / 'compiled.json').is_file():
            raise ValueError('Resume requires an existing compiled qualification')
    else:
        dest.mkdir(parents=True)
    asset, map_name = {
        'surface': ('M_Surface', 'Scene'),
        'lit': ('M_Lit', 'SceneLit'),
        'post_process': ('M_PostProcess_RGB', 'ScenePostProcessRGB'),
        'post_process_uv': ('M_PostProcess_UV', 'ScenePostProcessUV'),
    }[a.kind]
    scene_map = '/Game/CysfScene/' + map_name
    if a.vertex_factory is None:
        a.vertex_factory = '' if a.kind.startswith('post_process') else 'FLocalVertexFactory'
    if a.kind.startswith('post_process') and not a.scene_plan:
        a.scene_plan = str(ROOT / 'examples/unreal/android-post-process-plan.v1.json')
    camera = {}
    if a.scene_plan:
        from cyshaderforge.unreal_android_scene_plan import load

        camera = {'scene_plan': load(a.scene_plan)}
    native = {
        'engine_root': str(Path(a.engine).resolve()),
        'host_project': str(Path(a.host_project).resolve()),
        'worker_timeout': 600,
    }
    from cyshaderforge import unreal
    from cyshaderforge.unreal_android import inspect_apk

    configuration = {
        'stage': a.stage,
        'kind': a.kind,
        'map': scene_map,
        'material': '/Game/CysfScene/' + asset + '.' + asset,
        'shader_type': a.shader_type,
        'vertex_factory': a.vertex_factory,
        'permutation': a.permutation,
        'xr': a.xr,
        'apk_sha256': inspect_apk(a.apk)['apk_sha256'],
        **camera,
        **{k: native[k] for k in ('engine_root', 'host_project')},
    }
    with create_runtime(dest / 'runtime', memory_dir=dest / 'memory') as rt:
        actor = rt.authenticate(rt.create_client('Cooked Material contribution qualification')['token'])
        session = rt.create_session(actor, temporary=False)['sessionId']

        def call(op, parameters):
            print(op, flush=True)
            job = rt.submit(actor, session, op, parameters)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = rt.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                write_json(dest / (op + '-error-' + uuid.uuid4().hex[:8] + '.json'), job)
                raise RuntimeError(str(job.get('error')))
            return job['outputs']

        if a.resume:
            saved = json.loads((dest / 'compiled.json').read_text())
            exp = saved['experiment']
            ids = {k: saved[k] for k in ('correct', 'probe', 'incorrect')}
            if saved.get('configuration') != configuration:
                raise ValueError(
                    'Resume configuration changed; use the same APK, compiler host, selection, XR and camera plan'
                )
            report = unreal.report(exp)
            nodes = {v['id']: v for v in report['variants']}
            repairs = []
            for role in ('correct', 'probe', 'incorrect'):
                if nodes[ids[role]]['status'] in ('compiled', 'host_validated'):
                    continue
                original = unreal.prepare(exp, report['baseline'])['prompt']['source']
                codes = dict(zip(('correct', 'probe', 'incorrect'), variants(original, a.stage, a.kind)))
                repairs.append({'role': role, 'previous_variant': ids[role]})
                result = call(
                    'unreal_propose',
                    {
                        **native,
                        'experiment': exp,
                        'code': codes[role],
                        'changes': 'Recompile controlled ' + role + ' after a retained failed attempt; no gain claim',
                    },
                )
                ids[role] = result['variant']
            if repairs:
                write_json(dest / 'compiled.json', {**saved, **ids, 'repairs': [*saved.get('repairs', []), *repairs]})
        else:
            capture = Path(a.capture).resolve() if a.capture else dest / 'capture'
            if not a.capture:
                call(
                    'unreal_cook',
                    {
                        **native,
                        'maps': [scene_map],
                        'target_platform': 'Android_ASTC',
                        'capture_filter': asset,
                        'destination': str(capture),
                    },
                )
            cooked = json.loads((capture / 'cook.json').read_text())
            prefix = (
                ('FPostProcessMaterialPS' if a.stage == 'pixel' else 'FPostProcessMaterialVS')
                if a.kind.startswith('post_process')
                else ('TMobileBasePassPS' if a.stage == 'pixel' else 'TMobileBasePassVS')
            )
            rows = [
                r
                for r in cooked['captures']
                if (
                    r['selection']['shader_type'] == a.shader_type
                    if a.shader_type
                    else r['selection']['shader_type'].startswith(prefix)
                )
                and r['selection']['shader_format'] == 'SF_VULKAN_ES31_ANDROID'
                and r['selection'].get('vertex_factory', '') == a.vertex_factory
                and r['selection'].get('permutation_id', 0) == a.permutation
            ]
            if len(rows) != 1:
                raise ValueError(
                    'Choose one controlled mobile Material job with --shader-type/--vertex-factory/--permutation; matched '
                    + str(len(rows))
                )
            exp = call(
                'unreal_import',
                {'capture': str(capture / rows[0]['directory']), 'destination': str(dest / 'experiment')},
            )['experiment']
            source = call('unreal_prepare', {'experiment': exp})['prompt']['source']
            ids = {}
            for role, code in zip(('correct', 'probe', 'incorrect'), variants(source, a.stage, a.kind)):
                precondition = (
                    'zero-origin viewports' if a.stage == 'pixel' else 'all fixture vertices in front of each camera'
                )
                if a.kind.startswith('post_process') and a.stage == 'vertex':
                    precondition = 'controlled fullscreen vertex input x >= -16'
                result = call(
                    'unreal_propose',
                    {
                        **native,
                        'experiment': exp,
                        'code': code,
                        'changes': 'Controlled '
                        + a.stage
                        + ' '
                        + role
                        + ' fixture; requires '
                        + precondition
                        + '; no gain claim',
                    },
                )
                ids[role] = result['variant']
            baseline = result['report']['variants'][0]['result']['compilation']['output_hash']
            correct = next(v for v in result['report']['variants'] if v['id'] == ids['correct'])
            if correct['result']['compilation']['output_hash'] == baseline:
                raise ValueError('Qualification requires a distinct native correct candidate')
            write_json(dest / 'compiled.json', {'experiment': exp, **ids, 'configuration': configuration})
        report = unreal.report(exp)
        nodes = {v['id']: v for v in report['variants']}
        original = nodes[report['baseline']]['result']['compilation']
        for role in ('correct', 'probe', 'incorrect'):
            node = nodes[ids[role]]
            if (
                node['status'] not in ('compiled', 'host_validated')
                or node['result']['compilation'].get('bindings') != original['bindings']
            ):
                raise ValueError(
                    'Controlled '
                    + role
                    + ' did not compile with the original resource ABI; inspect the retained variant'
                )
        if (
            nodes[ids['correct']]['result']['compilation']['output_hash'] == original['output_hash']
            or nodes[ids['probe']]['result']['compilation']['output_hash'] == original['output_hash']
        ):
            raise ValueError('Correct candidate and visible probe must have distinct native code from the original')
        if a.prepare_only:
            print('Prepared: compiled controls retained; resume with the same arguments and --resume', flush=True)
            return
        for role in ('correct', 'incorrect'):
            expected = 'passed' if role == 'correct' else 'rejected_outputs'
            if a.resume and (dest / (role + '.json')).is_file():
                prior = json.loads((dest / (role + '.json')).read_text())
                node = next(v for v in unreal.report(exp)['variants'] if v['id'] == ids[role])
                records = node['result'].get('android_scene_validations', [])
                if prior['validation'] not in records:
                    raise ValueError('Saved verdict differs from verified experiment evidence')
                if prior['validation']['state'] == expected:
                    print('Reused verified ' + role + ' verdict', flush=True)
                    continue
            checked = call(
                'unreal_android_scene_validate',
                {
                    'experiment': exp,
                    'variant': ids[role],
                    'probe_variant': ids['probe'],
                    'apk': str(Path(a.apk).resolve()),
                    'map': scene_map,
                    'material': '/Game/CysfScene/' + asset + '.' + asset,
                    'android_device': a.android_device,
                    'worker_timeout': 180,
                    'xr': a.xr,
                    **camera,
                },
            )
            write_json(dest / (role + '.json'), checked)
            if checked['validation']['state'] != expected:
                raise ValueError('Unexpected ' + role + ' result: ' + checked['validation']['state'])
        export = dest / ('export-' + uuid.uuid4().hex[:8] if (dest / 'export').exists() else 'export')
        dataset = dest / ('dataset-' + uuid.uuid4().hex[:8] if (dest / 'dataset').exists() else 'dataset')
        call('unreal_export', {'experiment': exp, 'destination': str(export)})
        call('memory_export', {'destination': str(dataset)})
        write_json(
            dest / 'qualification.json',
            {
                'stage': a.stage,
                'kind': a.kind,
                'map': scene_map,
                'xr': a.xr,
                'correct_validated': True,
                'incorrect_rejected': True,
                'visible_probe_all_views': True,
                'distinct_native_candidate': True,
                'configuration': configuration,
                'export': str(export),
                'gain_claim': None,
            },
        )
        print('PASS: cooked ' + a.stage + ' Material contribution, correct and rejected controls', flush=True)


if __name__ == '__main__':
    main()
