"""Synthetic texture contracts and readbacks; actual GPU qualification is separate."""

import copy
import base64
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import pytest
from cyshaderforge import unreal, unreal_validation as host, unreal_material_texture as texture
from cyshaderforge.unreal_material_dependencies import snapshot, verify
from cyshaderforge.unreal_material_inputs import QUANTIZATION
from cyshaderforge.project import digest, write_json
from cyshaderforge.memory import TransformationMemory
from test_unreal import capture
from test_unreal_raster import RasterHost
from test_runtime import Context


def state(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / 'M_Textured.uasset'
    asset.write_bytes(b'synthetic texture material')
    result = {
        'asset_path': texture.ASSET,
        'asset_file': asset.name,
        'asset_sha256': digest(asset),
        'shader_output_hash': 'a' * 40,
        'input_suite': texture.validate(texture.DEFAULT),
        'dependencies': [],
    }
    for key, width, height in [('a', 4, 4), ('b', 3, 2)]:
        name = 'T_Cysf' + key.upper()
        file = root / (name + '.uasset')
        file.write_bytes(b'synthetic texture ' + key.encode())
        values = []
        for y in range(height):
            for x in range(width):
                values.extend(
                    ((x + 1) * 0.25, (y + 1) * 0.125, ((x + y) % 4 + 1) * 0.25, 1)
                    if key == 'a'
                    else ((x + 1) * 0.5, (y + 1) * 0.5, (x + 3 * y + 1) * 0.25, 1)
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
                'width': width,
                'height': height,
                'format': 'rgba16f_le',
                'filter': 'nearest',
                'address': 'wrap' if key == 'a' else 'clamp',
                'mips': 1,
                'srgb': False,
            }
        )
    return result


class TextureHost(RasterHost):
    def run(self, context, p):
        response = super().run(context, p)
        if p.get('action') != 'ValidateRaster':
            return response
        cap = unreal.load_capture(p['capture'])
        resources = texture.resources(p['capture'], cap['material_context'])
        folder = Path(p['destination'])
        code = Path(p['candidate']).read_text()
        cases = []
        from cyshaderforge.unreal_raster import SIZES, TOLERANCE

        for parameters in cap['material_context']['input_suite']['cases']:
            for width, height in SIZES:
                resource = resources[parameters['texture']]
                selected = resources['a'] if code == 'ignore swap' else resource
                selected = {**selected, 'address': 'clamp'} if code == 'ignore wrap' else selected
                actual_parameters = (
                    {**parameters, 'lod': math.floor(parameters['lod'])} if code == 'floor lod' else parameters
                )
                if code == 'ignore layer':
                    actual_parameters = {**parameters, 'layer': 0}
                actual = [
                    texture.expected(
                        selected, actual_parameters, x + (1 if code == 'shift samples' else 0), y, width, height
                    )
                    for y in range(height)
                    for x in range(width)
                ]
                if code == 'nonfinite':
                    actual[0] = (float('nan'), 0, 0, 1)
                expected = [
                    texture.expected(resource, parameters, x, y, width, height)
                    for y in range(height)
                    for x in range(width)
                ]
                failures = sum(
                    any(not math.isfinite(a) or abs(a - b) > TOLERANCE for a, b in zip(av, bv))
                    for av, bv in zip(actual, expected)
                )
                nonfinite = sum(not math.isfinite(v) for values in actual for v in values)
                error = max(abs(a - b) for av, bv in zip(actual, expected) for a, b in zip(av, bv) if math.isfinite(a))
                id = f"{parameters['id']}-image-{width}x{height}"
                file = folder / (id + '.rgba32f')
                values = [v for pixel in actual for v in pixel]
                file.write_bytes(struct.pack('<' + 'f' * len(values), *values))
                cases.append(
                    {
                        'id': id,
                        'input_id': parameters['id'],
                        'parameters': parameters,
                        'width': width,
                        'height': height,
                        'passed': failures == 0,
                        'failed_elements': failures,
                        'non_finite_elements': nonfinite,
                        'max_absolute_error': None if nonfinite else error,
                        'output': file.name,
                        'sha256': digest(file),
                    }
                )
        response['result'].update(
            cases=cases, outputs_validated=all(c['passed'] for c in cases), oracle_quantization=QUANTIZATION
        )
        write_json(folder / 'validation.json', response['result'])
        return response


def experiment(tmp_path, code='equivalent'):
    cap = capture(tmp_path, 'material', 'pixel')
    meta = unreal.load_capture(cap)
    meta['selection'].update(host.REGISTRY[texture.WORKLOAD]['selection'])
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


def test_point_oracle_known_texels_wrap_clamp_gain_and_zero():
    resource = {
        'width': 2,
        'height': 2,
        'address': 'wrap',
        'pixels': (0.25, 0, 0, 1, 0.5, 0.25, 0, 1, 0.75, 0.5, 0, 1, 1, 0.75, 0.125, 1),
    }
    case = {'uv_scale': [1, 1], 'uv_offset': [0, 0], 'gain': 1}
    assert texture.expected(resource, case, 1, 0, 2, 2) == (0.5, 0.25, 0, 1)
    case.update(uv_scale=[0, 0], uv_offset=[-0.25, 1.25])
    assert texture.expected(resource, case, 0, 0, 1, 1) == (0.5, 0.25, 0, 1)
    assert texture.expected({**resource, 'address': 'clamp'}, case, 0, 0, 1, 1) == (0.75, 0.5, 0, 1)
    case['gain'] = -1
    assert texture.expected(resource, case, 0, 0, 1, 1) == (0, 0, 0, 1)


@pytest.mark.parametrize(
    'code,passed',
    [
        ('equivalent', True),
        ('shift samples', False),
        ('ignore swap', False),
        ('ignore wrap', False),
        ('nonfinite', False),
    ],
)
def test_texture_inputs_validate_swaps_coordinates_and_sampling(tmp_path, code, passed):
    ctx, root, vid = experiment(tmp_path, code)
    result = host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    assert result['passed'] == passed and len(result['validation']['receipt']['cases']) == 20
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == (
        'validated_only' if passed else 'rejected_host_validation'
    )


@pytest.mark.parametrize('attack', ['duplicate', 'unknown_texture', 'nan', 'range', 'fraction', 'id'])
def test_invalid_texture_inputs(attack):
    suite = copy.deepcopy(texture.DEFAULT)
    if attack == 'duplicate':
        suite['cases'].append(suite['cases'][0])
    if attack == 'unknown_texture':
        suite['cases'][0]['texture'] = 'external'
    if attack == 'nan':
        suite['cases'][0]['gain'] = float('nan')
    if attack == 'range':
        suite['cases'][0]['uv_scale'][0] = 100
    if attack == 'fraction':
        suite['cases'][0]['gain'] = 0.1
    if attack == 'id':
        suite['cases'][0]['id'] = '../escape'
    with pytest.raises(ValueError):
        texture.validate(suite)


@pytest.mark.parametrize(
    'attack', ['srgb', 'mips', 'filter', 'dimensions', 'address', 'asset', 'duplicate', 'length', 'nonfinite']
)
def test_resource_contract_refuses_unsupported_or_forged_data(tmp_path, attack):
    material = state(tmp_path)
    row = material['dependencies'][0]
    if attack == 'srgb':
        row['srgb'] = True
    if attack == 'mips':
        row['mips'] = 2
    if attack == 'filter':
        row['filter'] = 'linear'
    if attack == 'dimensions':
        row['width'] = 2**30
    if attack == 'address':
        row['address'] = 'mirror'
    if attack == 'asset':
        row['asset_path'] = '/Game/Other'
    if attack == 'duplicate':
        material['dependencies'][1] = copy.deepcopy(row)
    if attack in ('length', 'nonfinite'):
        file = tmp_path / row['texels_file']
        file.write_bytes(b'' if attack == 'length' else struct.pack('<4e', float('nan'), 0, 0, 1) * 16)
        row['texels_sha256'] = digest(file)
    with pytest.raises(ValueError):
        texture.resources(tmp_path, material)


def test_dependency_snapshot_and_export_retain_assets_and_texels(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    unreal.export(root, tmp_path / 'export')
    shutil.rmtree(root)
    report = unreal.report(tmp_path / 'export/experiment')
    resource = report['capture']['material_context']['dependencies'][0]
    file = tmp_path / 'export/experiment/capture' / resource['texels_file']
    file.write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        unreal.report(tmp_path / 'export/experiment')


def test_prepare_and_training_export_keep_raw_texture_inputs_after_cleanup(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, TextureHost(), 'engine', 'host')
    prompt = unreal.prepare(root)['prompt']
    assert len(prompt['material_resource_inputs']) == 2
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid)
    memory.export(tmp_path / 'dataset')
    shutil.rmtree(root)
    row = json.loads((tmp_path / 'dataset/examples.jsonl').read_text())
    assert len(row['resource_inputs']) == 2
    for resource in row['resource_inputs']:
        raw = base64.b64decode(resource['texels_base64'], validate=True)
        assert hashlib.sha256(raw).hexdigest() == resource['texels_sha256']
        assert len(raw) == resource['width'] * resource['height'] * 8


@pytest.mark.parametrize('attack', ['state', 'coverage', 'parameters', 'quantization'])
def test_receipt_cannot_change_texture_context_or_test_coverage(tmp_path, attack):
    class FalseHost(TextureHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                receipt = result['result']
                if attack == 'state':
                    receipt['material_state']['dependencies'][0]['address'] = 'clamp'
                if attack == 'coverage':
                    receipt['cases'][-1] = receipt['cases'][0]
                if attack == 'parameters':
                    receipt['cases'][0]['parameters'] = {**receipt['cases'][0]['parameters'], 'texture': 'b'}
                if attack == 'quantization':
                    receipt.pop('oracle_quantization')
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, FalseHost(), 'engine', 'host')
