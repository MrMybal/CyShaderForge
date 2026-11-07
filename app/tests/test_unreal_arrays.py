"""Synthetic array contracts; native layer selection is qualified separately."""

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
    unreal_material_arrays as arrays,
)
from cyshaderforge.project import digest, write_json
from cyshaderforge.memory import TransformationMemory
from test_unreal import capture
from test_unreal_texture import TextureHost
from test_runtime import Context


def state(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / 'M_ArrayTextured.uasset'
    asset.write_bytes(b'synthetic array material')
    result = {
        'asset_path': arrays.ASSET,
        'asset_file': asset.name,
        'asset_sha256': digest(asset),
        'shader_output_hash': 'a' * 40,
        'input_suite': arrays.validate(arrays.DEFAULT),
        'dependencies': [],
    }
    for which, key, width, height, layers in [(0, 'a', 4, 4, 3), (1, 'b', 3, 2, 2)]:
        name = 'T_CysfArray' + key.upper()
        file = root / (name + '.uasset')
        file.write_bytes(b'synthetic array ' + key.encode())
        values = []
        for layer in range(layers):
            for y in range(height):
                for x in range(width):
                    values.extend(
                        (
                            (x + 1) * 0.25 + layer * 2 + which * 0.5,
                            (y + 1) * 0.125 + layer * 0.5,
                            ((x + y) % 4 + 1) * 0.25 + layer,
                            1,
                        )
                    )
        texels = root / (name + '.rgba16f')
        texels.write_bytes(struct.pack('<' + 'e' * len(values), *values))
        result['dependencies'].append(
            {
                'key': key,
                'kind': 'texture2darray',
                'asset_path': '/Game/CysfDemo/' + name,
                'asset_file': file.name,
                'asset_sha256': digest(file),
                'texels_file': texels.name,
                'texels_sha256': digest(texels),
                'width': width,
                'height': height,
                'layers': layers,
                'mips': 1,
                'format': 'rgba16f_le',
                'filter': 'nearest',
                'address': 'wrap' if key == 'a' else 'clamp',
                'srgb': False,
                'layer_layout': [{'layer': i, 'offset': i * width * height * 8} for i in range(layers)],
            }
        )
    return result


def experiment(tmp_path, code='equivalent'):
    cap = capture(tmp_path, 'material', 'pixel')
    meta = unreal.load_capture(cap)
    meta['selection'].update(host.REGISTRY[arrays.WORKLOAD]['selection'])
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


def test_known_array_layers_addressing_and_gain():
    r = {
        'kind': 'texture2darray',
        'filter': 'nearest',
        'address': 'wrap',
        'width': 2,
        'height': 1,
        'layers': 3,
        'pixels': (0.25, 0, 0, 1, 0.5, 0, 0, 1, 2, 1, 0, 1, 2.5, 1, 0, 1, 4, 2, 1, 1, 4.5, 2, 1, 1),
    }
    c = {'layer': 2, 'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1}
    assert arrays.expected(r, c, 1, 0, 2, 1) == (4.5, 2, 1, 1)
    c.update(layer=1.0, uv_scale=[0, 0], uv_offset=[-0.25, 2])
    assert arrays.expected(r, c, 0, 0, 1, 1) == (2.5, 1, 0, 1)
    assert arrays.expected({**r, 'address': 'clamp'}, c, 0, 0, 1, 1) == (2, 1, 0, 1)
    c['gain'] = -1
    assert arrays.expected(r, c, 0, 0, 1, 1) == (0, 0, 0, 1)


@pytest.mark.parametrize(
    'code,passed',
    [
        ('equivalent', True),
        ('ignore layer', False),
        ('ignore swap', False),
        ('ignore wrap', False),
        ('shift samples', False),
        ('nonfinite', False),
    ],
)
def test_array_readbacks_and_memory(tmp_path, code, passed):
    ctx, root, vid = experiment(tmp_path, code)
    result = host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert result['passed'] == passed and len(result['validation']['receipt']['cases']) == 40
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == (
        'validated_only' if passed else 'rejected_host_validation'
    )


@pytest.mark.parametrize(
    'attack', ['fraction', 'out_of_bounds', 'negative', 'duplicate', 'oracle', 'nan', 'gain', 'range']
)
def test_invalid_array_inputs(attack):
    suite = copy.deepcopy(arrays.DEFAULT)
    if attack == 'fraction':
        suite['cases'][0]['layer'] = 0.5
    if attack == 'out_of_bounds':
        suite['cases'][4]['layer'] = 2
    if attack == 'negative':
        suite['cases'][0]['layer'] = -1
    if attack == 'duplicate':
        suite['cases'].append(suite['cases'][0])
    if attack == 'oracle':
        suite['oracle'] = 'point_texture_emissive_v1'
    if attack == 'nan':
        suite['cases'][0]['layer'] = float('nan')
    if attack == 'gain':
        suite['cases'][0]['gain'] = float('inf')
    if attack == 'range':
        suite['cases'][0]['uv_scale'][0] = 5
    with pytest.raises(ValueError):
        arrays.validate(suite)


@pytest.mark.parametrize(
    'attack', ['offset', 'order', 'dimension', 'count', 'length', 'filter', 'srgb', 'duplicate', 'asset', 'nonfinite']
)
def test_array_resource_tampering(tmp_path, attack):
    s = state(tmp_path)
    r = s['dependencies'][0]
    if attack == 'offset':
        r['layer_layout'][1]['offset'] += 8
    if attack == 'order':
        r['layer_layout'].reverse()
    if attack == 'dimension':
        r['width'] = 3
    if attack == 'count':
        r['layers'] = 2
    if attack == 'length':
        (tmp_path / r['texels_file']).write_bytes(b'wrong')
        r['texels_sha256'] = digest(tmp_path / r['texels_file'])
    if attack == 'filter':
        r['filter'] = 'bilinear'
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
        arrays.resources(tmp_path, s)


def test_array_exports_and_dataset_keep_all_layers_after_cleanup(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert unreal.prepare(root)['prompt']['host_workload']['id'] == arrays.WORKLOAD
    unreal.export(root, tmp_path / 'export')
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid)
    memory.export(tmp_path / 'dataset')
    shutil.rmtree(root)
    report = unreal.report(tmp_path / 'export/experiment')
    assert report['capture']['material_context']['input_suite'] == arrays.DEFAULT
    row = json.loads((tmp_path / 'dataset/examples.jsonl').read_text())
    for resource in row['resource_inputs']:
        raw = base64.b64decode(resource['texels_base64'], validate=True)
        assert hashlib.sha256(raw).hexdigest() == resource['texels_sha256']
        assert len(raw) == resource['width'] * resource['height'] * resource['layers'] * 8


@pytest.mark.parametrize('attack', ['layer', 'layers', 'layout', 'coverage', 'quantization'])
def test_array_receipt_cannot_relabel_results(tmp_path, attack):
    class ForgedHost(TextureHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                receipt = result['result']
                if attack == 'layer':
                    receipt['cases'][0]['parameters'] = {**receipt['cases'][0]['parameters'], 'layer': 1}
                if attack == 'layers':
                    receipt['material_state']['dependencies'][0]['layers'] = 2
                if attack == 'layout':
                    receipt['material_state']['dependencies'][0]['layer_layout'][1]['offset'] += 8
                if attack == 'coverage':
                    receipt['cases'][-1] = receipt['cases'][0]
                if attack == 'quantization':
                    receipt.pop('oracle_quantization')
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, ForgedHost(), 'engine', 'host')


def test_point_profile_cannot_claim_array_inputs(tmp_path):
    from test_unreal_texture import state as point_state

    s = point_state(tmp_path)
    s['input_suite'] = arrays.DEFAULT
    with pytest.raises(ValueError):
        textures.resources(tmp_path, s)
