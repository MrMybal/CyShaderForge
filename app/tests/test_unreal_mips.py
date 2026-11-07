"""Synthetic mip contracts/oracle tests; GPU receipts are qualified separately."""

import base64
import copy
import hashlib
import json
from pathlib import Path
import shutil
import struct
import pytest
from cyshaderforge import (
    unreal,
    unreal_validation as host,
    unreal_material_texture as textures,
    unreal_material_mips as mips,
)
from cyshaderforge.project import digest, write_json
from cyshaderforge.memory import TransformationMemory
from test_unreal import capture
from test_unreal_texture import TextureHost
from test_runtime import Context


def state(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / 'M_MipTextured.uasset'
    asset.write_bytes(b'synthetic mip material')
    result = {
        'asset_path': mips.ASSET,
        'asset_file': asset.name,
        'asset_sha256': digest(asset),
        'shader_output_hash': 'a' * 40,
        'input_suite': mips.validate(mips.DEFAULT),
        'dependencies': [],
    }
    for which, key, size, count in [(0, 'a', 8, 4), (1, 'b', 4, 3)]:
        name = 'T_CysfMip' + key.upper()
        file = root / (name + '.uasset')
        file.write_bytes(b'synthetic mip texture ' + key.encode())
        values = []
        layout = []
        for lod in range(count):
            n = max(1, size >> lod)
            layout.append({'width': n, 'height': n, 'offset': len(values) * 2})
            for y in range(n):
                for x in range(n):
                    values.extend(
                        (
                            (x + 1) * 0.125 + lod * 2 + which * 0.5,
                            (y + 1) * 0.125 + lod * 0.5,
                            ((x + y) % 4 + 1) * 0.125 + lod,
                            1,
                        )
                    )
        texels = root / (name + '.rgba16f')
        texels.write_bytes(struct.pack('<' + 'e' * len(values), *values))
        result['dependencies'].append(
            {
                'key': key,
                'kind': 'texture2d',
                'asset_path': '/Game/CysfDemo/' + name,
                'asset_file': file.name,
                'asset_sha256': digest(file),
                'texels_file': texels.name,
                'texels_sha256': digest(texels),
                'width': size,
                'height': size,
                'format': 'rgba16f_le',
                'filter': 'bilinear',
                'address': 'wrap' if key == 'a' else 'clamp',
                'mips': count,
                'mip_layout': layout,
                'srgb': False,
            }
        )
    return result


def experiment(tmp_path, code='equivalent'):
    cap = capture(tmp_path, 'material', 'pixel')
    meta = unreal.load_capture(cap)
    meta['selection'].update(host.REGISTRY[mips.WORKLOAD]['selection'])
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


def test_bilinear_known_values_address_edges_and_explicit_mip():
    r = {
        'filter': 'bilinear',
        'address': 'clamp',
        'mip_layout': [{'width': 2, 'height': 2, 'offset': 0}, {'width': 1, 'height': 1, 'offset': 32}],
        'pixels': (0, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 4, 2, 1, 1),
    }
    c = {'lod': 0, 'uv_scale': [0, 0], 'uv_offset': [0.5, 0.5], 'gain': 1}
    assert mips.expected(r, c, 0, 0, 1, 1) == (0.5, 0.5, 0, 1)
    c['uv_offset'] = [0, 0]
    assert mips.expected(r, c, 0, 0, 1, 1) == (0, 0, 0, 1)
    assert mips.expected({**r, 'address': 'wrap'}, c, 0, 0, 1, 1) == (0.5, 0.5, 0, 1)
    c['lod'] = 1
    assert mips.expected(r, c, 0, 0, 1, 1) == (4, 2, 1, 1)
    c['gain'] = -1
    assert mips.expected(r, c, 0, 0, 1, 1) == (0, 0, 0, 1)
    c.update(lod=0, gain=1, uv_offset=[0.265625, 0.25])
    assert mips.expected(r, c, 0, 0, 1, 1) == (0.0625, 0, 0, 1)


@pytest.mark.parametrize(
    'code,passed', [('equivalent', True), ('shift samples', False), ('ignore wrap', False), ('nonfinite', False)]
)
def test_mip_readbacks_and_transformation_evidence(tmp_path, code, passed):
    ctx, root, vid = experiment(tmp_path, code)
    result = host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert result['passed'] == passed and len(result['validation']['receipt']['cases']) == 30
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == (
        'validated_only' if passed else 'rejected_host_validation'
    )


@pytest.mark.parametrize('attack', ['fractional_lod', 'out_of_chain', 'negative', 'duplicate', 'oracle', 'nan'])
def test_invalid_mip_inputs(attack):
    suite = copy.deepcopy(mips.DEFAULT)
    if attack == 'fractional_lod':
        suite['cases'][0]['lod'] = 0.5
    if attack == 'out_of_chain':
        suite['cases'][-1]['lod'] = 3
    if attack == 'negative':
        suite['cases'][0]['lod'] = -1
    if attack == 'duplicate':
        suite['cases'].append(suite['cases'][0])
    if attack == 'oracle':
        suite['oracle'] = 'point_texture_emissive_v1'
    if attack == 'nan':
        suite['cases'][0]['gain'] = float('nan')
    with pytest.raises(ValueError):
        mips.validate(suite)


@pytest.mark.parametrize(
    'attack', ['offset', 'dimension', 'count', 'length', 'filter', 'srgb', 'duplicate', 'asset', 'nonfinite']
)
def test_mip_resource_tampering(tmp_path, attack):
    s = state(tmp_path)
    r = s['dependencies'][0]
    if attack == 'offset':
        r['mip_layout'][1]['offset'] += 8
    if attack == 'dimension':
        r['mip_layout'][1]['width'] = 3
    if attack == 'count':
        r['mips'] = 3
    if attack == 'length':
        (tmp_path / r['texels_file']).write_bytes(b'wrong')
        r['texels_sha256'] = digest(tmp_path / r['texels_file'])
    if attack == 'filter':
        r['filter'] = 'nearest'
    if attack == 'srgb':
        r['srgb'] = True
    if attack == 'duplicate':
        s['dependencies'][1] = copy.deepcopy(r)
    if attack == 'asset':
        r['asset_path'] = '/Game/Other'
    if attack == 'nonfinite':
        p = tmp_path / r['texels_file']
        p.write_bytes(struct.pack('<e', float('nan')) + p.read_bytes()[2:])
        r['texels_sha256'] = digest(p)
    with pytest.raises(ValueError):
        mips.resources(tmp_path, s)


def test_mip_export_and_dataset_survive_source_cleanup(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert unreal.prepare(root)['prompt']['host_workload']['id'] == mips.WORKLOAD
    unreal.export(root, tmp_path / 'export')
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid)
    memory.export(tmp_path / 'dataset')
    shutil.rmtree(root)
    report = unreal.report(tmp_path / 'export/experiment')
    assert report['capture']['material_context']['input_suite'] == mips.DEFAULT
    row = json.loads((tmp_path / 'dataset/examples.jsonl').read_text())
    for resource in row['resource_inputs']:
        raw = base64.b64decode(resource['texels_base64'], validate=True)
        assert hashlib.sha256(raw).hexdigest() == resource['texels_sha256']
        assert len(raw) == sum(m['width'] * m['height'] * 8 for m in resource['mip_layout'])


def test_point_profile_cannot_claim_bilinear_inputs(tmp_path):
    from test_unreal_texture import state as point_state

    s = point_state(tmp_path)
    s['input_suite'] = mips.DEFAULT
    with pytest.raises(ValueError, match='profile'):
        textures.resources(tmp_path, s)


def test_integral_json_float_lod_is_supported(tmp_path):
    s = state(tmp_path)
    c = copy.deepcopy(mips.DEFAULT['cases'][1])
    c['lod'] = 1.0
    s['input_suite'] = {**mips.DEFAULT, 'cases': [c]}
    r = mips.resources(tmp_path, s)['a']
    assert mips.expected(r, c, 2, 3, 7, 5) == mips.expected(r, {**c, 'lod': 1}, 2, 3, 7, 5)


@pytest.mark.parametrize('attack', ['lod', 'layout', 'coverage', 'quantization'])
def test_mip_receipt_cannot_relabel_inputs_or_resources(tmp_path, attack):
    class ForgedHost(TextureHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                receipt = result['result']
                if attack == 'lod':
                    receipt['cases'][0]['parameters'] = {**receipt['cases'][0]['parameters'], 'lod': 1}
                if attack == 'layout':
                    receipt['material_state']['dependencies'][0]['mip_layout'][1]['offset'] += 8
                if attack == 'coverage':
                    receipt['cases'][-1] = receipt['cases'][0]
                if attack == 'quantization':
                    receipt.pop('oracle_quantization')
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, ForgedHost(), 'engine', 'host')
