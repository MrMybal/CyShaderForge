"""Synthetic contract/readback tests; these do not claim actual raster execution."""

import json
import math
import shutil
import struct
from pathlib import Path
import pytest
from cyshaderforge import unreal, unreal_validation as host, unreal_raster as raster
from cyshaderforge import unreal_material_inputs as material_inputs
from cyshaderforge.history import History
from cyshaderforge.memory import TransformationMemory
from cyshaderforge.project import digest, write_json
from test_runtime import Context
from test_unreal import capture
from test_unreal_validation import Host


class RasterHost(Host):
    def __init__(self):
        self.different_companion = False

    def run(self, context, p):
        if p.get('action') != 'ValidateRaster':
            result = super().run(context, p)
            result['compilation']['bindings'] = {}
            write_json(Path(p['destination']) / 'compilation.json', result['compilation'])
            return result
        cap = unreal.load_capture(p['capture'])
        spec = host.adapter_for(cap)
        code = Path(p['candidate']).read_text()
        folder = Path(p['destination'])
        folder.mkdir(parents=True)
        companion = folder / 'companion'
        companion.mkdir()
        child = capture(companion, 'global', 'pixel' if spec['id'] == 'controlled_vertex_v1' else 'vertex')
        meta = unreal.load_capture(child)
        vertex = spec['id'] != 'controlled_vertex_v1'
        typename = 'FCysfRasterVS' if vertex else 'FCysfRasterPS'
        meta['selection'].update(
            shader_type=typename,
            entry='MainVS' if vertex else 'MainPS',
            permutation_id=0,
            shader_format=cap['selection']['shader_format'],
        )
        write_json(child / 'capture.json', meta)
        compiled = companion / 'compiled'
        compiled.mkdir()
        (compiled / 'shader.uebin').write_bytes(
            b'different' if self.different_companion and code != 'original' else b'companion'
        )
        compilation = {
            'compiled': True,
            'bindings': {},
            'engine_version': cap['engine_version'],
            'context_id': meta['context_id'],
            'candidate_sha256': meta['files'][meta['source']],
            'artifact_encoding': 'uncompressed_rhi_shader_code_v1',
            'artifact_sha256': digest(compiled / 'shader.uebin'),
        }
        write_json(compiled / 'compilation.json', compilation)
        proof = {
            'shader_type': typename,
            'capture': 'companion/capture/capture.json',
            'compilation': 'companion/compiled/compilation.json',
            'artifact': 'companion/compiled/shader.uebin',
            'artifact_sha256': digest(compiled / 'shader.uebin'),
            'files': {f.relative_to(folder).as_posix(): digest(f) for f in companion.rglob('*') if f.is_file()},
        }
        cases = []
        parameterized = spec['id'] == material_inputs.WORKLOAD
        input_cases = cap['material_context']['input_suite']['cases'] if parameterized else [None]
        for parameters in input_cases:
            for width, height in raster.SIZES:
                expected = lambda x, y: (
                    material_inputs.expected(parameters) if parameterized else raster.expected_pixel(spec['id'], x, y)
                )
                values = [list(expected(x, y)) for y in range(height) for x in range(width)]
                if code == 'ignore parameters':
                    values = [list(material_inputs.expected(input_cases[0])) for _ in values]
                if code == 'wrong output' and width == 7:
                    values[0][0] += 0.125
                if code == 'wrong coverage' and width == 2:
                    values[-1] = [0, 0, 0, 0]
                if code == 'non finite' and width == 1:
                    values[0][0] = float('nan')
                flattened = [v for pixel in values for v in pixel]
                non_finite = sum(not math.isfinite(v) for v in flattened)
                deltas = [
                    abs(v - r)
                    for i, pixel in enumerate(values)
                    for v, r in zip(pixel, expected(i % width, i // width))
                    if math.isfinite(v)
                ]
                failures = sum(
                    any(
                        not math.isfinite(v) or abs(v - r) > raster.TOLERANCE
                        for v, r in zip(pixel, expected(i % width, i // width))
                    )
                    for i, pixel in enumerate(values)
                )
                prefix = parameters['id'] + '-' if parameterized else ''
                file = folder / f'{prefix}image-{width}x{height}.rgba32f'
                file.write_bytes(struct.pack('<' + 'f' * len(flattened), *flattened))
                cases.append(
                    {
                        'id': file.stem,
                        'width': width,
                        'height': height,
                        'passed': failures == 0,
                        'failed_elements': failures,
                        'non_finite_elements': non_finite,
                        'max_absolute_error': None if non_finite else max(deltas),
                        'output': file.name,
                        'sha256': digest(file),
                        **({'input_id': parameters['id'], 'parameters': parameters} if parameterized else {}),
                    }
                )
        result = {
            'schemaVersion': 1,
            'workload_id': spec['id'],
            'context_id': cap['context_id'],
            'candidate_sha256': digest(Path(p['candidate'])),
            'artifact_sha256': digest(Path(p['artifact'])),
            'engine_version': cap['engine_version'],
            'hardware': {'name': 'Synthetic GPU', 'vendor_id': 1, 'device_id': 2, 'driver_version': 'test'},
            'plugin_sha256': 'a' * 64,
            'backend': 'Vulkan' if p['backend'] == 'vulkan' else 'D3D12',
            'conditions': 'Synthetic raster contract data',
            'scope': 'Synthetic test only',
            'benchmarked': False,
            'outputs_validated': all(c['passed'] for c in cases),
            'cases': cases,
            'companions': [proof],
            'absolute_tolerance': raster.TOLERANCE,
            'readback_format': 'rgba32f_le',
            'render_target_format': 'rgba16f',
        }
        if spec['selection']['family'] == 'material':
            result['material_state'] = {**cap['material_context'], 'uniform_buffer_layout_hash': 123}
        if parameterized:
            result['oracle_quantization'] = material_inputs.QUANTIZATION
        write_json(folder / 'validation.json', result)
        return {'ok': True, 'result': result, 'directory': str(folder), 'log': str(folder / 'engine.log')}


def experiment(tmp_path, kind='pixel', code='equivalent'):
    spec = host.REGISTRY[f'controlled_{kind}_v1']
    cap = capture(tmp_path, spec['selection']['family'], spec['selection']['stage'])
    data = unreal.load_capture(cap)
    data['selection'].update(spec['selection'])
    write_json(cap / 'capture.json', data)
    if kind.startswith('material'):
        path = spec['material_asset']
        file = 'material-assets/' + path.rsplit('/', 1)[1] + '.uasset'
        asset = cap / file
        asset.parent.mkdir()
        asset.write_bytes(b'synthetic material snapshot')
        data['files'][file] = digest(asset)
        data['material_context'] = {
            'asset_path': path,
            'asset_file': file,
            'asset_sha256': digest(asset),
            'shader_output_hash': 'a' * 40,
        }
        if kind == 'material_parameters':
            data['material_context']['input_suite'] = material_inputs.validate(material_inputs.DEFAULT)
        data['uniform_buffer_layouts'] = {'Material': 123}
        write_json(cap / 'capture.json', data)
    ctx = Context(tmp_path / 'job')
    root = unreal.create(ctx, cap)['experiment']
    vid = unreal.propose(ctx, root, code, RasterHost(), 'engine', 'host')['variant']
    return ctx, Path(root), vid


@pytest.mark.parametrize('kind', ['vertex', 'pixel', 'material', 'material_parameters'])
@pytest.mark.parametrize(
    'code,passed', [('equivalent', True), ('wrong output', False), ('wrong coverage', False), ('non finite', False)]
)
def test_raster_readbacks_detect_outputs_coverage_and_nonfinite(tmp_path, kind, code, passed):
    ctx, root, vid = experiment(tmp_path, kind, code)
    result = host.validate(ctx, root, vid, RasterHost(), 'engine', 'host')
    assert result['passed'] == passed and result['validation']['workload_id'] == f'controlled_{kind}_v1'
    assert len(result['validation']['receipt']['cases']) == (25 if kind == 'material_parameters' else 5)
    outcome = TransformationMemory(tmp_path / 'memory').record(root, vid)
    assert outcome['outcome'] == ('validated_only' if passed else 'rejected_host_validation')
    assert outcome['pattern']['statistics']['wins'] == 0


def test_raster_export_retains_companion_integrity_after_move(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    host.validate(ctx, root, vid, RasterHost(), 'engine', 'host')
    unreal.export(root, tmp_path / 'export')
    shutil.rmtree(root)
    report = unreal.report(tmp_path / 'export/experiment')
    record = report['variants'][-1]['result']['host_validations'][-1]
    companion = record['receipt']['companions'][0]
    (Path(record['directory']) / companion['artifact']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='evidence changed'):
        unreal.report(tmp_path / 'export/experiment')


@pytest.mark.parametrize('attack', ['verdict', 'workload', 'tolerance', 'companion', 'shape'])
def test_raster_false_receipts_are_rejected_and_saved(tmp_path, attack):
    class FalseHost(RasterHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                receipt = result['result']
                if attack == 'verdict':
                    receipt['cases'][0]['passed'] = False
                if attack == 'workload':
                    receipt['workload_id'] = 'controlled_global_v1'
                if attack == 'tolerance':
                    receipt['absolute_tolerance'] = 100
                if attack == 'companion':
                    receipt['companions'][0]['shader_type'] = 'FCysfRasterPS'
                if attack == 'shape':
                    receipt['cases'][0]['width'] = 2**30
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, FalseHost(), 'engine', 'host')
    report = unreal.report(root)
    assert report['variants'][0]['result']['host_validations'][-1]['state'] == 'error'


def test_raster_explicit_wrong_adapter_is_refused_before_launch(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError, match='No host workload'):
        host.validate(ctx, root, vid, RasterHost(), 'engine', 'host', workload='controlled_vertex_v1')


def test_changed_companion_is_an_error_without_a_positive_memory_label(tmp_path):
    ctx, root, vid = experiment(tmp_path)
    worker = RasterHost()
    worker.different_companion = True
    with pytest.raises(ValueError, match='companion changed'):
        host.validate(ctx, root, vid, worker, 'engine', 'host')
    record = unreal.report(root)['variants'][-1]['result']['host_validations'][-1]
    assert record['state'] == 'error' and 'comparison-error.json' in record['files']
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == 'inconclusive'


def test_material_state_identity_is_independently_checked(tmp_path):
    class WrongMaterial(RasterHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster':
                result['result']['material_state']['asset_sha256'] = 'b' * 64
                write_json(Path(p['destination']) / 'validation.json', result['result'])
            return result

    ctx, root, vid = experiment(tmp_path, 'material')
    with pytest.raises(ValueError, match='Material asset'):
        host.validate(ctx, root, vid, WrongMaterial(), 'engine', 'host')


def test_material_capture_requires_retained_asset_snapshot(tmp_path):
    _, root, _ = experiment(tmp_path, 'material')
    file = root / 'capture/capture.json'
    data = json.loads(file.read_text())
    data['material_context']['asset_sha256'] = 'b' * 64
    write_json(file, data)
    with pytest.raises(ValueError, match='not retained'):
        unreal.load_capture(file.parent)


@pytest.mark.parametrize('field', ['plugin_sha256', 'conditions'])
def test_changed_execution_environment_is_saved_as_error(tmp_path, field):
    class ChangedHost(RasterHost):
        def run(self, ctx, p):
            result = super().run(ctx, p)
            if p.get('action') == 'ValidateRaster' and Path(p['candidate']).read_text() != 'original':
                result['result'][field] = 'b' * 64 if field == 'plugin_sha256' else 'Different conditions'
                write_json(Path(p['destination']) / 'validation.json', result['result'])
            return result

    ctx, root, vid = experiment(tmp_path)
    with pytest.raises(ValueError, match='environment changed'):
        host.validate(ctx, root, vid, ChangedHost(), 'engine', 'host')
    assert unreal.report(root)['variants'][-1]['result']['host_validations'][-1]['state'] == 'error'
