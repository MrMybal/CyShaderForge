"""Independently inspect cooked Android renderer images and GPU timestamp samples."""

import json
from pathlib import Path
from .project import confined, digest
from .validation import stats


def verify(root, *, require_xr=False, expected_plan=None):
    root = Path(root)
    value = json.loads((root / 'scene-readbacks.json').read_text(encoding='utf-8-sig'))
    if value.get('schemaVersion') != 1 or value.get('workload_id') != 'unreal_android_scene_v1':
        raise ValueError('Expected the Android runtime scene harness receipt')
    if not value.get('real_rhi') or value.get('backend') != 'Vulkan' or not value.get('requires_cooked_data'):
        raise ValueError('Android scene proof requires a real cooked Vulkan renderer')
    if not value.get('gpu') or not value.get('driver_version') or not value.get('engine_version'):
        raise ValueError('Scene hardware/driver/engine identity is incomplete')
    plan = value.get('scene_plan')
    count = 3
    if plan is not None:
        from .unreal_android_scene_plan import load, validate

        validate(plan)
        file = root.parent / 'scene-plan.json'
        if load(file) != plan or digest(file) != value.get('scene_plan_sha256'):
            raise ValueError('Native scene plan differs from the transferred camera request')
        count = len(plan['cases'])
        if 'rendering' in plan:
            actual = value.get('rendering_configuration', {})
            if any(
                type(actual.get(k)) is not (int if k == 'backbuffer_dither_bits' else bool) or actual[k] != v
                for k, v in plan['rendering'].items()
            ):
                raise ValueError('Native renderer configuration differs from the requested HDR/post-process settings')
            if actual.get('capture_source') != 'final_color_ldr':
                raise ValueError('Scene capture source differs from the declared BGRA8 workload')
    if expected_plan is not None and plan != expected_plan:
        raise ValueError('Executed scene cameras differ from the requested plan')
    policy = value.get('rendering_configuration', {}).get('capture_policy')
    if 'capture_policy' in value.get('rendering_configuration', {}):
        expected = {
            'plan_warmup_cycles': 1,
            'plan_warmup_captures': 10 * count,
            'per_case_warmup': 3,
            'per_case_repetitions': 7,
        }
        if not isinstance(policy, dict) or any(
            type(policy.get(k)) is not int or policy[k] != v for k, v in expected.items()
        ):
            raise ValueError('Native capture warmup policy is incomplete or inconsistent')
    outputs = value.get('outputs', [])
    if len(outputs) != 2 * count or {(r['phase'], r['view']) for r in outputs} != {
        (p, i) for p in ('reference', 'repeat') for i in range(count)
    }:
        raise ValueError('All declared reference/repeat camera views are required')
    if len({r['file'].lower() for r in outputs}) != len(outputs):
        raise ValueError('Ambiguous scene readback paths')
    rows = {}
    native = True
    nonblank = True
    for output in outputs:
        width, height = output['width'], output['height']
        if type(width) != int or type(height) != int or not 1 <= width <= 1024 or not 1 <= height <= 1024:
            raise ValueError('Invalid scene extent')
        if plan:
            case = plan['cases'][output['view']]
            if (output.get('id'), width, height) != (case['id'], case['width'], case['height']):
                raise ValueError('Scene output differs from its camera id or extent')
            if 'temporal_frame_index' in case:
                replay = output.get('temporal_replay', {})
                expected = {
                    'frame_index': case['temporal_frame_index'],
                    'output_frame_index': case['temporal_frame_index'],
                    'view_setups': 10,
                }
                if not isinstance(replay, dict) or any(
                    type(replay.get(k)) is not int or replay[k] != v for k, v in expected.items()
                ):
                    raise ValueError('Native temporal replay differs from the requested capture sequence')
            elif 'temporal_replay' in output:
                raise ValueError('Unrequested temporal replay in scene capture')
        elif 'temporal_replay' in output:
            raise ValueError('Unrequested temporal replay in scene capture')
        file = confined(root, output['file'])
        data = file.read_bytes()
        if len(data) != width * height * 4 or not output.get('saved'):
            raise ValueError('Scene pixel count differs from its receipt')
        samples = output['samples_us']
        if len(samples) != 7:
            raise ValueError('Expected seven GPU samples per view')
        summary = stats(samples, 0.2)
        native &= all(t > 0 for t in samples)
        foreground = sum(any(data[i + j] > 3 for j in range(3)) for i in range(0, len(data), 4))
        varied = len({data[i : i + 3] for i in range(0, len(data), 4)}) > 1
        nonblank &= foreground >= 32 and varied
        rows[(output['phase'], output['view'])] = {
            'data': data,
            'row': {
                **output,
                'sha256': digest(file),
                'foreground_pixels': foreground,
                'varied': varied,
                'statistics': summary,
            },
        }
    cameras = []
    for view in range(count):
        a, b = rows[('reference', view)], rows[('repeat', view)]
        if (a['row']['width'], a['row']['height']) != (b['row']['width'], b['row']['height']):
            raise ValueError('Repeated view extent changed')
        failed = sum(abs(x - y) > 1 for x, y in zip(a['data'], b['data']))
        cameras.append({'view': view, 'passed': failed == 0, 'failed_channels': failed, 'channel_tolerance': 1})
        if plan:
            cameras[-1]['id'] = plan['cases'][view]['id']
    native &= bool(value.get('actors')) and bool(value.get('residents'))
    native &= not require_xr or value.get('xr_active') is True
    if value.get('passed') != native:
        raise ValueError('Runtime scene summary differs from its declared checks')
    stable = all(c['passed'] for c in cameras)
    return {
        **value,
        'outputs': [v['row'] for v in rows.values()],
        'cases': cameras,
        'stable': stable,
        'nonblank': nonblank,
        'passed': bool(native and stable and nonblank),
        'independently_verified': True,
        'gain_claim': None,
        'benchmarked': all(not r['row']['statistics'].get('under_resolution') for r in rows.values()),
        'scope': 'Repeated cooked scene images and SceneCapture GPU intervals; no selected-shader contribution proof or whole-game gain',
    }
