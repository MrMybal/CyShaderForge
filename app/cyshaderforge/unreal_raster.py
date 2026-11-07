"""Independent readback and companion checks for controlled Unreal raster workloads."""

import json
import math
import struct
from .project import confined, digest
from . import unreal
from . import unreal_material_inputs as inputs
from . import unreal_material_texture as textures

SIZES = ((1, 1), (2, 3), (7, 5), (16, 16), (31, 17))
TOLERANCE = 0.0001


def verify_material_demo(root, metadata):
    from pathlib import Path
    from .unreal_validation import _check_receipt

    root = Path(root).resolve()
    file = confined(root, metadata['validation_receipt'])
    if digest(file) != metadata['validation_sha256']:
        raise ValueError('Material demo validation receipt changed')
    capture = unreal.load_capture(root / 'preview/capture')
    compiled = json.loads((root / 'preview/compiled/compilation.json').read_text(encoding='utf-8-sig'))
    if (
        compiled.get('context_id') != capture['context_id']
        or compiled.get('candidate_sha256') != capture['files'][capture['source']]
        or compiled.get('artifact_sha256') != digest(root / 'preview/compiled/shader.uebin')
    ):
        raise ValueError('Material demo compilation identity differs')
    node = {'source_sha256': capture['files'][capture['source']], 'result': {'compilation': compiled}}
    passed = _check_receipt(file.parent, json.loads(file.read_text(encoding='utf-8-sig')), capture, node)
    if metadata['outputs_validated'] != passed:
        raise ValueError('Material demo verdict differs from readbacks')
    return passed


def expected_pixel(workload, x, y):
    return (
        (0.25, 0.5, 0.75, 1.0)
        if workload == 'controlled_material_v1'
        else ((x % 8 + 1) / 16, (y % 8 + 1) / 16, 0.75, 1.0)
    )


def check(directory, receipt, capture, capture_root=None):
    textured = receipt['workload_id'] in textures.WORKLOADS
    parameterized = receipt['workload_id'] in (inputs.WORKLOAD, *textures.WORKLOADS)
    if receipt['workload_id'] in ('controlled_material_v1', inputs.WORKLOAD, *textures.WORKLOADS):
        expected = capture.get('material_context', {})
        actual = receipt.get('material_state', {})
        if (
            not expected
            or expected.get('asset_path')
            != (
                textures.ASSETS[textures.WORKLOADS.index(receipt['workload_id'])]
                if textured
                else inputs.ASSET
                if parameterized
                else '/Game/CysfDemo/M_Controlled'
            )
            or any(
                actual.get(k) != expected.get(k)
                for k in ('asset_path', 'asset_file', 'asset_sha256', 'shader_output_hash')
            )
            or actual.get('uniform_buffer_layout_hash') != capture.get('uniform_buffer_layouts', {}).get('Material')
        ):
            raise ValueError('Material asset, resident shader or uniform layout identity differs')
        if actual.get('input_suite') != expected.get('input_suite'):
            raise ValueError('Material input suite identity differs')
        if actual.get('dependencies') != expected.get('dependencies'):
            raise ValueError('Material dependency identity differs')
    if (
        receipt['absolute_tolerance'] != TOLERANCE
        or receipt['readback_format'] != 'rgba32f_le'
        or receipt['render_target_format'] != 'rgba16f'
    ):
        raise ValueError('Raster validation format or tolerance changed')
    suite = (
        textures.validate(capture['material_context']['input_suite'])
        if textured
        else inputs.validate(capture['material_context']['input_suite'])
        if parameterized
        else None
    )
    if textured:
        if capture_root is None:
            raise ValueError('Texture replay requires its verified capture resources')
        texture_resources = textures.resources(capture_root, capture['material_context'])
        if receipt.get('oracle_quantization') != inputs.QUANTIZATION:
            raise ValueError('Texture Material quantization differs')
    if parameterized:
        quantization = receipt.get('oracle_quantization')
        if quantization is None:
            # Early qualification used only exact half values. Preserve those proofs;
            # an ambiguous conversion must carry an explicit quantization contract.
            if any(inputs.expected(c) != inputs.raw_expected(c) for c in suite['cases']):
                raise ValueError('Material quantization is missing for inexact half values')
        elif quantization != inputs.QUANTIZATION:
            raise ValueError('Material quantization contract differs')
    parameters = {c['id']: c for c in suite['cases']} if suite else {'': None}
    coverage = {(key, w, h) for key in parameters for w, h in SIZES}
    if (
        len(receipt['cases']) != len(coverage)
        or {(c.get('input_id', ''), c['width'], c['height']) for c in receipt['cases']} != coverage
    ):
        raise ValueError('Incomplete raster validation cases')
    overall = True
    for case in receipt['cases']:
        width, height = case['width'], case['height']
        file = confined(directory, case['output'])
        selected = parameters[case.get('input_id', '')]
        if parameterized and case.get('parameters') != selected:
            raise ValueError('Raster case parameters differ from captured inputs')
        if digest(file) != case['sha256']:
            raise ValueError('Raster readback checksum mismatch')
        data = file.read_bytes()
        if len(data) != width * height * 16:
            raise ValueError('Raster readback has an unexpected length')
        values = struct.unpack('<' + 'f' * (width * height * 4), data)
        failures = 0
        non_finite = 0
        max_error = 0.0
        for index in range(width * height):
            expected = (
                textures.expected(
                    texture_resources[selected['texture']], selected, index % width, index // width, width, height
                )
                if textured
                else inputs.expected(selected)
                if parameterized
                else expected_pixel(receipt['workload_id'], index % width, index // width)
            )
            different = False
            for value, reference in zip(values[index * 4 : index * 4 + 4], expected):
                if not math.isfinite(value):
                    non_finite += 1
                    different = True
                else:
                    delta = abs(value - reference)
                    max_error = max(max_error, delta)
                    different |= delta > TOLERANCE
            failures += different
        actual_max = case['max_absolute_error']
        max_matches = (
            actual_max is None
            if non_finite
            else isinstance(actual_max, (float, int))
            and math.isclose(actual_max, max_error, rel_tol=1e-9, abs_tol=1e-12)
        )
        expected_id = (selected['id'] + '-' if parameterized else '') + f'image-{width}x{height}'
        if (
            case['id'] != expected_id
            or case['failed_elements'] != failures
            or case['non_finite_elements'] != non_finite
            or case['passed'] != (failures == 0)
            or not max_matches
        ):
            raise ValueError('Raster receipt differs from independent readback verification')
        overall &= failures == 0
    companions = receipt['companions']
    if len(companions) != 1:
        raise ValueError('Raster workload requires exactly one companion')
    companion = companions[0]
    files = companion['files']
    required_type = 'FCysfRasterPS' if receipt['workload_id'] == 'controlled_vertex_v1' else 'FCysfRasterVS'
    if companion['shader_type'] != required_type:
        raise ValueError('Wrong controlled companion shader')
    for name, sha in files.items():
        if digest(confined(directory, name)) != sha:
            raise ValueError('Raster companion evidence changed')
    if any(name not in files for name in (companion['capture'], companion['compilation'], companion['artifact'])):
        raise ValueError('Raster companion files are not declared')
    manifest = confined(directory, companion['capture'])
    code = unreal.load_capture(manifest.parent)
    selected = code['selection']
    vertex = required_type.endswith('VS')
    if (
        code['engine_version'] != capture['engine_version']
        or selected.get('shader_type') != required_type
        or selected.get('family') != 'global'
        or selected.get('stage') != ('vertex' if vertex else 'pixel')
        or selected.get('entry') != ('MainVS' if vertex else 'MainPS')
        or selected.get('permutation_id') != 0
        or selected.get('shader_format') != capture['selection']['shader_format']
    ):
        raise ValueError('Raster companion selection differs')
    needed = [manifest.parent / name for name in code['files']]
    if any(p.relative_to(directory).as_posix() not in files for p in needed):
        raise ValueError('Raster companion capture is incomplete')
    compiled = json.loads(confined(directory, companion['compilation']).read_text(encoding='utf-8-sig'))
    if (
        not compiled.get('compiled')
        or compiled.get('engine_version') != capture['engine_version']
        or compiled.get('context_id') != code['context_id']
        or compiled.get('candidate_sha256') != code['files'][code['source']]
        or compiled.get('bindings') != {}
        or compiled.get('artifact_encoding') != 'uncompressed_rhi_shader_code_v1'
        or compiled.get('artifact_sha256') != companion['artifact_sha256']
        or digest(confined(directory, companion['artifact'])) != companion['artifact_sha256']
    ):
        raise ValueError('Raster companion compilation identity differs')
    if receipt['outputs_validated'] != overall:
        raise ValueError('Raster receipt verdict differs from readback verification')
    return overall
