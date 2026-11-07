"""Synthetic trilinear contract/oracle tests, separate from native GPU qualification."""

import base64
import copy
import hashlib
import json
from pathlib import Path
import shutil
import pytest
from cyshaderforge import (
    unreal,
    unreal_validation as host,
    unreal_material_texture as textures,
    unreal_material_trilinear as tri,
)
from cyshaderforge.project import digest, write_json
from cyshaderforge.memory import TransformationMemory
from test_unreal import capture
from test_unreal_mips import state as mip_state
from test_unreal_texture import TextureHost
from test_runtime import Context


def state(root):
    result = mip_state(root)
    result['asset_path'] = tri.ASSET
    result['input_suite'] = tri.validate(tri.DEFAULT)
    for row in result['dependencies']:
        row['asset_path'] = '/Game/CysfDemo/T_CysfTri' + row['key'].upper()
        row['filter'] = 'trilinear'
    return result


def experiment(tmp_path, code='equivalent'):
    cap = capture(tmp_path, 'material', 'pixel')
    meta = unreal.load_capture(cap)
    meta['selection'].update(host.REGISTRY[tri.WORKLOAD]['selection'])
    write_json(cap / 'capture.json', meta)
    material = state(tmp_path / 'assets')
    unreal.attach_material_context(cap, material, tmp_path / 'assets')
    meta = json.loads((cap / 'capture.json').read_text())
    meta['uniform_buffer_layouts'] = {'Material': 123}
    write_json(cap / 'capture.json', meta)
    ctx = Context(tmp_path / 'job')
    root = unreal.create(ctx, cap)['experiment']
    vid = unreal.propose(ctx, root, code, TextureHost(), 'engine', 'host')['variant']
    return ctx, Path(root), vid


def test_known_fractional_lod_interpolation_and_last_level():
    r = {
        'filter': 'trilinear',
        'address': 'clamp',
        'mips': 3,
        'mip_layout': [
            {'width': 2, 'height': 2, 'offset': 0},
            {'width': 1, 'height': 1, 'offset': 32},
            {'width': 1, 'height': 1, 'offset': 40},
        ],
        'pixels': (0, 0, 0, 1) * 4 + (2, 1, 0, 1) + (6, 3, 1, 1),
    }
    c = {'lod': 0.25, 'uv_scale': [0, 0], 'uv_offset': [0.5, 0.5], 'gain': 1}
    assert tri.expected(r, c, 0, 0, 1, 1) == (0.5, 0.25, 0, 1)
    c['lod'] = 0.9375
    assert tri.expected(r, c, 0, 0, 1, 1) == (1.875, 0.9375, 0, 1)
    c['lod'] = 1.5
    assert tri.expected(r, c, 0, 0, 1, 1) == (4, 2, 0.5, 1)
    c['lod'] = 2
    assert tri.expected(r, c, 0, 0, 1, 1) == (6, 3, 1, 1)
    c['gain'] = -1
    assert tri.expected(r, c, 0, 0, 1, 1) == (0, 0, 0, 1)


@pytest.mark.parametrize(
    'code,passed',
    [
        ('equivalent', True),
        ('floor lod', False),
        ('ignore swap', False),
        ('ignore wrap', False),
        ('shift samples', False),
        ('nonfinite', False),
    ],
)
def test_trilinear_readbacks_and_memory(tmp_path, code, passed):
    ctx, root, vid = experiment(tmp_path, code)
    result = host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert result['passed'] == passed and len(result['validation']['receipt']['cases']) == 40
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == (
        'validated_only' if passed else 'rejected_host_validation'
    )


@pytest.mark.parametrize('attack', ['fraction', 'out_of_chain', 'negative', 'duplicate', 'oracle', 'nan', 'inf'])
def test_invalid_trilinear_inputs(attack):
    suite = copy.deepcopy(tri.DEFAULT)
    if attack == 'fraction':
        suite['cases'][0]['lod'] = 0.1
    if attack == 'out_of_chain':
        suite['cases'][-1]['lod'] = 2.0625
    if attack == 'negative':
        suite['cases'][0]['lod'] = -0.0625
    if attack == 'duplicate':
        suite['cases'].append(suite['cases'][0])
    if attack == 'oracle':
        suite['oracle'] = 'bilinear_mip_emissive_grid16_v1'
    if attack == 'nan':
        suite['cases'][0]['lod'] = float('nan')
    if attack == 'inf':
        suite['cases'][0]['gain'] = float('inf')
    with pytest.raises(ValueError):
        tri.validate(suite)


@pytest.mark.parametrize('attack', ['offset', 'dimension', 'count', 'filter', 'srgb', 'duplicate', 'asset'])
def test_trilinear_resources_refuse_tampering(tmp_path, attack):
    s = state(tmp_path)
    r = s['dependencies'][0]
    if attack == 'offset':
        r['mip_layout'][1]['offset'] += 8
    if attack == 'dimension':
        r['mip_layout'][1]['width'] = 3
    if attack == 'count':
        r['mips'] = 3
    if attack == 'filter':
        r['filter'] = 'bilinear'
    if attack == 'srgb':
        r['srgb'] = True
    if attack == 'duplicate':
        s['dependencies'][1] = copy.deepcopy(r)
    if attack == 'asset':
        r['asset_path'] = '/Game/Other'
    with pytest.raises(ValueError):
        tri.resources(tmp_path, s)


def test_trilinear_exports_keep_all_texels_and_fractional_cases(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert unreal.prepare(root)['prompt']['host_workload']['id'] == tri.WORKLOAD
    unreal.export(root, tmp_path / 'export')
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid)
    memory.export(tmp_path / 'dataset')
    shutil.rmtree(root)
    report = unreal.report(tmp_path / 'export/experiment')
    assert report['capture']['material_context']['input_suite'] == tri.DEFAULT
    row = json.loads((tmp_path / 'dataset/examples.jsonl').read_text())
    for resource in row['resource_inputs']:
        raw = base64.b64decode(resource['texels_base64'], validate=True)
        assert hashlib.sha256(raw).hexdigest() == resource['texels_sha256']
        assert len(raw) == sum(m['width'] * m['height'] * 8 for m in resource['mip_layout'])


@pytest.mark.parametrize('attack', ['lod', 'filter', 'coverage', 'quantization'])
def test_trilinear_receipt_cannot_relabel_results(tmp_path, attack):
    class ForgedHost(TextureHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                receipt = result['result']
                if attack == 'lod':
                    receipt['cases'][0]['parameters'] = {**receipt['cases'][0]['parameters'], 'lod': 0.5}
                if attack == 'filter':
                    receipt['material_state']['dependencies'][0]['filter'] = 'bilinear'
                if attack == 'coverage':
                    receipt['cases'][-1] = receipt['cases'][0]
                if attack == 'quantization':
                    receipt.pop('oracle_quantization')
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, ForgedHost(), 'engine', 'host')


def test_bilinear_profile_refuses_fractional_suite(tmp_path):
    s = mip_state(tmp_path)
    s['input_suite'] = tri.DEFAULT
    with pytest.raises(ValueError):
        textures.resources(tmp_path, s)
