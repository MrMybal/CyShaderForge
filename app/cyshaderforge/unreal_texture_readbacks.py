"""Independent exact CPU oracle for native texture input and guarded buffer output."""

import json
from pathlib import Path
import struct
from .project import confined, digest
from .unreal_texture_plan import load, expected, extent, SENTINEL
from .unreal_scene import valid_shader_hash

WORKLOAD = 'unreal_texture_compute_v1'
SHADER = 'FCysfTextureProbeCS'


def verify(root, *, expected_plan=None, expected_output_hash=''):
    root = Path(root)
    report = json.loads((root / 'texture-readbacks.json').read_text(encoding='utf-8-sig'))
    if (
        type(report.get('schemaVersion')) != int
        or report['schemaVersion'] != 1
        or report.get('workload_id') != WORKLOAD
        or report.get('shader_type') != SHADER
        or report.get('format') != 'r32_uint'
        or report.get('real_rhi') is not True
        or report.get('requires_cooked_data') is not True
        or report.get('backend') not in ('D3D12', 'Vulkan')
        or not report.get('gpu')
        or not report.get('driver_version')
    ):
        raise ValueError('Expected a cooked real-RHI R32_UINT texture proof with hardware identity')
    for key in ('output_hash', 'resident_output_hash'):
        if not valid_shader_hash(report.get(key), report.get('engine_version', '')):
            raise ValueError('Invalid texture native shader identity')
    if expected_output_hash and report['output_hash'].lower() != expected_output_hash.lower():
        raise ValueError('Texture runtime executed a different native shader')
    file = root.parent / 'compute-plan.json'
    plan = load(file)
    if (
        report.get('compute_plan') != plan
        or report.get('compute_plan_sha256') != digest(file)
        or (expected_plan is not None and plan != expected_plan)
    ):
        raise ValueError('Texture compute plan differs from the requested/transferred input data')
    rows = report.get('cases', [])
    if (
        len(rows) != len(plan['cases'])
        or [r.get('id') for r in rows] != [r['id'] for r in plan['cases']]
        or len({str(r.get('file')).lower() for r in rows}) != len(rows)
    ):
        raise ValueError('Incomplete or ambiguous texture case coverage')
    checked = []
    for row, case in zip(rows, plan['cases']):
        w, h = extent(case)
        count = w * h
        for key, value in {
            'count': count,
            'width': w,
            'height': h,
            'mip_level': case['mip_level'],
            'guard_elements': 64,
            'dispatch_groups_x': (w + 7) // 8,
            'dispatch_groups_y': (h + 7) // 8,
        }.items():
            if type(row.get(key)) != int or row[key] != value:
                raise ValueError('Texture extent/mip/guard/dispatch receipt differs from the plan')
        file = confined(root, row['file'])
        data = file.read_bytes()
        if len(data) != (count + 64) * 4:
            raise ValueError('Texture output readback size differs from declared extent and guards')
        values = struct.unpack('<' + 'I' * (count + 64), data)
        failed = sum(a != b for a, b in zip(values[:count], expected(case)))
        guards = sum(v != SENTINEL for v in values[count:])
        passed = failed + guards == 0
        if type(row.get('passed')) != bool or row['passed'] != passed:
            raise ValueError('Native texture verdict differs from the independent CPU oracle')
        checked.append({**row, 'sha256': digest(file), 'failed_elements': failed, 'guard_failures': guards})
    if (
        type(report.get('passed')) != bool
        or report['passed'] != all(r['passed'] for r in checked)
        or report.get('benchmarked') is not False
    ):
        raise ValueError('Texture summary differs from independently verified cases')
    override = report.get('runtime_override')
    if (
        not isinstance(override, dict)
        or any(type(override.get(k)) != bool for k in ('hooks_compiled', 'requested', 'loaded'))
        or type(override.get('applied')) != int
        or override['applied'] < 0
    ):
        raise ValueError('Missing native texture substitution acknowledgement')
    return {
        **report,
        'cases': checked,
        'independently_verified': True,
        'gain_claim': None,
        'scope': 'Declared R32_UINT Texture2D mip loads, scalar cases and guarded uint32 outputs only; no filtered/float/general shader or performance claim',
    }
