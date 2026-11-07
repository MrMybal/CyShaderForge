"""Explicit host workloads; native shader execution is never inferred from compilation."""

from pathlib import Path
import json
import struct
import uuid
from .history import History, utc
from .project import confined, digest, write_json
from . import unreal


COUNTS = (0, 1, 63, 64, 65, 257, 4097)
WORKLOAD = {
    'id': 'controlled_global_v1',
    'selection': {'shader_type': 'FCysfSmokeCS', 'family': 'global', 'stage': 'compute', 'entry': 'MainCS'},
    'artifact_encoding': 'uncompressed_rhi_shader_code_v1',
    'counts': list(COUNTS),
    'dispatch': 'max(1, ceil(count / 64)) x 1 x 1',
    'resources': [
        {'name': 'Count', 'type': 'uint32'},
        {'name': 'Output', 'type': 'RWStructuredBuffer<uint32>', 'elements': 'count + 64'},
    ],
    'comparison': 'exact uint32; output[i]=(i*17)^0x5a5a; 64 guard values remain 0xcdcdcdcd',
    'scope': 'Controlled Global Shader only; no general scene equivalence, benchmark or cook authorization',
    'qualification': 'UE 5.5.4 D3D12 correctness verified on RTX 3090 and AMD integrated GPU in 0.11. Targeted Vulkan compilation is separate from RHI replay; Vulkan SM5 and SM6 replay remain unqualified after initial global cache timeouts in 0.11.',
    'benchmarked': False,
}

RUNTIME_WORKLOAD = {
    **WORKLOAD,
    'id': 'controlled_runtime_global_v1',
    'selection': {**WORKLOAD['selection'], 'shader_type': 'FCysfRuntimeProbeCS'},
    'scope': 'Opt-in Runtime Qualification Harness Global Shader; exact integer CPU oracle and guard sentinels. Cooked runtime is a separate check.',
    'qualification': 'Native harness compilation verified; runtime/cook qualification is reported separately.',
}

from .unreal_raster import SIZES

RASTER_WORKLOADS = [
    {
        'id': identifier,
        'selection': {
            'shader_type': shader_type,
            'family': family,
            'stage': stage,
            'entry': entry,
            'permutation_id': 0,
        },
        'artifact_encoding': 'uncompressed_rhi_shader_code_v1',
        'sizes': [list(s) for s in SIZES],
        'comparison': 'Independent CPU RGBA formula, finite channels, absolute tolerance 0.0001',
        'resources': (
            [{'name': 'Material', 'type': 'Unreal evaluated uniform buffer; internal samplers only'}]
            if family == 'material'
            else []
        ),
        'scope': 'Controlled raster workload and declared material uniforms only; no general scene, benchmark or cook authorization',
        'qualification': 'New adapter; consult retained qualification reports for tested hardware/backends. Compilation alone is insufficient.',
        'benchmarked': False,
    }
    for identifier, shader_type, family, stage, entry in (
        ('controlled_vertex_v1', 'FCysfRasterVS', 'global', 'vertex', 'MainVS'),
        ('controlled_pixel_v1', 'FCysfRasterPS', 'global', 'pixel', 'MainPS'),
        ('controlled_material_v1', 'FCysfMaterialPreviewPS', 'material', 'pixel', 'MainPS'),
    )
]
REGISTRY = {r['id']: r for r in (WORKLOAD, RUNTIME_WORKLOAD, *RASTER_WORKLOADS)}
from .unreal_material_inputs import ASSET, WORKLOAD as PARAMETER_WORKLOAD

REGISTRY['controlled_material_v1']['material_asset'] = '/Game/CysfDemo/M_Controlled'
REGISTRY[PARAMETER_WORKLOAD] = {
    **REGISTRY['controlled_material_v1'],
    'id': PARAMETER_WORKLOAD,
    'material_asset': ASSET,
    'inputs': 'Immutable input_suite in material_context; each scalar/vector set is tested at all five image sizes',
    'comparison': 'Direct3D RGBA16F round-to-zero CPU oracle: max(0, Color * Gain + Bias), alpha 1; standard Unreal emissive clamp, absolute tolerance 0.0001',
}
from . import unreal_material_texture as textures

REGISTRY[textures.WORKLOAD] = {
    **REGISTRY[PARAMETER_WORKLOAD],
    'id': textures.WORKLOAD,
    'material_asset': textures.ASSET,
    'selection': {**REGISTRY[PARAMETER_WORKLOAD]['selection'], 'shader_type': textures.SHADER},
    'resources': [
        {'name': 'Material', 'type': 'Unreal evaluated uniform buffer, one declared Texture2D and samplers'},
        {'name': 'CysfInvExtent', 'type': 'float2'},
        {'name': 'CysfUVTransform', 'type': 'float4'},
    ],
    'comparison': 'CPU nearest sample of snapshotted linear half texels at mip 0, declared wrap/clamp, gain and Direct3D RTZ output',
    'scope': 'Controlled point-sampled unlit Texture2D graph only; no general scene, benchmark or cook authorization',
}


from . import unreal_material_mips as mips

REGISTRY[mips.WORKLOAD] = {
    **REGISTRY[textures.WORKLOAD],
    'id': mips.WORKLOAD,
    'material_asset': mips.ASSET,
    'selection': {**REGISTRY[textures.WORKLOAD]['selection'], 'shader_type': mips.SHADER},
    'resources': [
        *REGISTRY[textures.WORKLOAD]['resources'],
        {'name': 'CysfSampleGrid', 'type': 'float4; mip texel grid16 and reciprocal'},
    ],
    'comparison': 'CPU bilinear interpolation of packed RGBA16F mip chain at explicit integer LOD, snapped grid16 UV, wrap/clamp, gain and RTZ output',
    'scope': 'Controlled unlit bilinear/integer-mip graph with explicit UV grid only; no derivatives, trilinear, general scene or cook authorization',
}


from . import unreal_material_trilinear as trilinear

REGISTRY[trilinear.WORKLOAD] = {
    **REGISTRY[mips.WORKLOAD],
    'id': trilinear.WORKLOAD,
    'material_asset': trilinear.ASSET,
    'selection': {**REGISTRY[mips.WORKLOAD]['selection'], 'shader_type': trilinear.SHADER},
    'resources': [
        *REGISTRY[textures.WORKLOAD]['resources'],
        {'name': 'CysfSampleGrid', 'type': 'float4; coarse mip grid4 and reciprocal'},
    ],
    'comparison': 'CPU bilinear samples at floor/ceil explicit LOD, fractional blend in 1/16 steps, coarse-mip grid4 UV, wrap/clamp, gain and RTZ output',
    'scope': 'Controlled unlit trilinear graph with explicit fractional LOD and UV grid; no derivatives, general scene or cook authorization',
}


from . import unreal_material_arrays as arrays

REGISTRY[arrays.WORKLOAD] = {
    **REGISTRY[textures.WORKLOAD],
    'id': arrays.WORKLOAD,
    'material_asset': arrays.ASSET,
    'selection': {**REGISTRY[textures.WORKLOAD]['selection'], 'shader_type': arrays.SHADER},
    'resources': [
        {'name': 'Material', 'type': 'Unreal evaluated uniform buffer, one Texture2DArray and samplers'},
        *REGISTRY[textures.WORKLOAD]['resources'][1:],
    ],
    'comparison': 'CPU nearest sample of the selected integer array layer at mip zero, wrap/clamp, gain and RTZ output',
    'scope': 'Controlled unlit Texture2DArray graph with declared layers; no general scene or cook authorization',
}


def adapter_for(capture):
    return next(
        (
            r
            for r in REGISTRY.values()
            if all(capture['selection'].get(k) == v for k, v in r['selection'].items())
            and (
                'material_asset' not in r
                or capture.get('material_context', {}).get('asset_path') == r['material_asset']
            )
        ),
        None,
    )


def workloads(root=None):
    rows = [dict(r) for r in REGISTRY.values()]
    if root:
        with History(Path(root), writable=False) as h:
            capture = unreal.verify(h)
        for row in rows:
            row['applicable'] = adapter_for(capture) == REGISTRY[row['id']]
            row['reason'] = (
                'Controlled shader selection matches'
                if row['applicable']
                else 'This capture needs its own host workload adapter and representative data'
            )
    rows.append(
        {
            'id': 'unreal_scene_v1',
            'operation': 'unreal_scene_validate',
            'requires_scene': True,
            'requires_coverage_probe': True,
            'scope': 'Renderer scene images for resident Global/Material/Mesh Material shaders, or a registered scene shader-map provider; strict source/artifact/binding identity and repeated/restored references.',
            'applicable': None,
            'reason': 'Supply a scene bundle and independently compiled coverage probe; applicability is resolved against the actual resident shader map',
        }
    )
    rows.append(
        {
            'id': 'unreal_android_material_scene_v1',
            'operation': 'unreal_android_scene_validate',
            'requires_apk_runtime_hook': True,
            'requires_coverage_probe': True,
            'scope': 'Cooked Android Material vertex/pixel native content hash, declared map/camera plan and repeated/restored views; no production cook or performance authorization.',
            'applicable': (
                capture['selection'].get('family') in ('material', 'mesh_material')
                and capture['selection'].get('stage') in ('vertex', 'pixel')
                and capture['selection'].get('shader_format') == 'SF_VULKAN_ES31_ANDROID'
            )
            if root
            else None,
            'reason': 'Requires a source-built development APK with the optional cooked-library RHI hook and a visible probe in every declared view',
        }
    )
    rows.append(
        {
            'id': 'unreal_android_buffer_compute_v1',
            'operation': 'unreal_android_buffer_validate',
            'requires_apk_runtime_hook': True,
            'requires_compute_plan': True,
            'benchmarked': False,
            'applicable': all(
                capture['selection'].get(k) == v
                for k, v in {
                    'family': 'global',
                    'stage': 'compute',
                    'shader_type': 'FCysfBufferProbeCS',
                    'shader_format': 'SF_VULKAN_ES31_ANDROID',
                }.items()
            )
            if root
            else None,
            'comparison': 'Declared uint32 multiply/add/xor inputs, exact modulo arithmetic, 64 guards; original/candidate/restored in one APK',
            'scope': 'Fixed buffer ABI only; no arbitrary Global shader, production cook or performance qualification',
            'reason': 'Requires the compiled FCysfBufferProbeCS harness and an explicit UnrealBufferComputePlan v1',
        }
    )
    rows.append(
        {
            'id': 'unreal_android_texture_compute_v1',
            'operation': 'unreal_android_texture_validate',
            'requires_apk_runtime_hook': True,
            'requires_compute_plan': True,
            'benchmarked': False,
            'applicable': all(
                capture['selection'].get(k) == v
                for k, v in {
                    'family': 'global',
                    'stage': 'compute',
                    'shader_type': 'FCysfTextureProbeCS',
                    'shader_format': 'SF_VULKAN_ES31_ANDROID',
                }.items()
            )
            if root
            else None,
            'comparison': 'Declared R32_UINT mip loads, exact multiply/add/xor outputs and 64 guards; original/candidate/restored in one APK',
            'scope': 'Fixed Texture2D<uint> ABI only; no filtering/float/general shader, production cook or performance qualification',
            'reason': 'Requires the compiled FCysfTextureProbeCS harness and an explicit UnrealTextureComputePlan v1',
        }
    )
    return {
        'workloads': rows,
        'scope': 'Controlled CPU oracles and declared renderer scenes use separate operations. Catalog membership and compilation do not establish execution coverage.',
    }


def _check_receipt(directory, receipt, capture, node, capture_root=None):
    spec = REGISTRY.get(receipt.get('workload_id'))
    if spec is None or adapter_for(capture) != spec:
        raise ValueError('Host receipt workload differs from capture adapter')
    raster = spec['id'] not in ('controlled_global_v1', 'controlled_runtime_global_v1')
    schema = json.loads(
        (
            Path(__file__).parent
            / 'schemas'
            / ('unreal-raster-validation-v1.schema.json' if raster else 'unreal-validation-v1.schema.json')
        ).read_text(encoding='utf8')
    )
    from jsonschema import Draft202012Validator

    errors = list(Draft202012Validator(schema).iter_errors(receipt))
    if errors:
        raise ValueError('Invalid host validation receipt: ' + errors[0].message)
    expected_backend = 'Vulkan' if 'VULKAN' in capture['selection']['shader_format'] else 'D3D12'
    if receipt['backend'] != expected_backend:
        raise ValueError('Host receipt backend differs from captured shader format')
    if (
        receipt['context_id'] != capture['context_id']
        or receipt['candidate_sha256'] != node['source_sha256']
        or receipt['artifact_sha256'] != node['result']['compilation']['artifact_sha256']
        or receipt['engine_version'] != capture['engine_version']
    ):
        raise ValueError('Host validation receipt does not match the compiled source/context/artifact')
    if raster:
        from .unreal_raster import check

        return check(directory, receipt, capture, capture_root)
    cases = receipt['cases']
    if len(cases) != len(COUNTS) or {c['count'] for c in cases} != set(COUNTS):
        raise ValueError('Incomplete host validation cases')
    overall = True
    for case in cases:
        count = case['count']
        file = confined(directory, case['output'])
        if digest(file) != case['sha256']:
            raise ValueError('Host readback checksum mismatch')
        data = file.read_bytes()
        if len(data) != (count + 64) * 4:
            raise ValueError('Host readback has an unexpected length')
        actual = struct.unpack('<' + 'I' * (count + 64), data)
        failures = sum(v != (((i * 17) ^ 0x5A5A) if i < count else 0xCDCDCDCD) for i, v in enumerate(actual))
        if (
            case['id'] != f'count-{count}'
            or case['guard_elements'] != 64
            or case['groups_x'] != max(1, (count + 63) // 64)
            or case['failed_elements'] != failures
            or case['passed'] != (failures == 0)
        ):
            raise ValueError('Host receipt differs from independent readback verification')
        overall &= failures == 0
    if receipt['outputs_validated'] != overall:
        raise ValueError('Host receipt verdict differs from readback verification')
    return overall


def verify_record(root, capture, node, record):
    if record.get('workload_id') == 'unreal_scene_v1':
        from .unreal_scene import verify_record as verify_scene

        return verify_scene(root, capture, node, record)
    directory = Path(record['directory']).resolve()
    if not directory.is_relative_to(root):
        raise ValueError('Host validation directory escaped experiment')
    if not record['files']:
        raise ValueError('Host validation has no retained evidence')
    for name, sha in record['files'].items():
        if digest(confined(directory, name)) != sha:
            raise ValueError('Host validation evidence changed')
    if record['state'] != 'error':
        receipt = json.loads((directory / 'validation.json').read_text(encoding='utf-8-sig'))
        if receipt != record['receipt']:
            raise ValueError('Host receipt changed')
        if receipt['workload_id'] != record['workload_id']:
            raise ValueError('Stored workload identity changed')
        passed = _check_receipt(directory, receipt, capture, node, root / 'capture')
        if record['state'] != ('passed' if passed else 'rejected_outputs'):
            raise ValueError('Host validation state mismatch')


def validate(context, root, variant, worker, engine, host_project, *, workload='auto', backend='d3d12', adapter=0):
    if workload != 'auto' and workload not in REGISTRY:
        raise ValueError('Unknown host workload')
    root = Path(root).resolve()
    with History(root) as h:
        capture = unreal.verify(h)
        spec = adapter_for(capture) if workload == 'auto' else REGISTRY[workload]
        if spec is None or adapter_for(capture) != spec:
            raise ValueError('No host workload adapter for this capture; compilation alone remains available')
        workload = spec['id']
        if workload in (PARAMETER_WORKLOAD, *textures.WORKLOADS) and backend != 'd3d12':
            raise ValueError(
                'Parameterized Material currently defines the Direct3D float16 conversion oracle; Vulkan replay needs separate qualification'
            )
        if spec['selection']['family'] == 'material' and (
            not capture.get('material_context') or not capture.get('uniform_buffer_layouts', {}).get('Material')
        ):
            raise ValueError(
                'Material workload requires a new material_fixture index with the asset snapshot and uniform layout'
            )
        shader_format = capture['selection']['shader_format']
        expected = (
            'vulkan'
            if shader_format in ('SF_VULKAN_SM5', 'SF_VULKAN_SM6')
            else 'd3d12'
            if shader_format == 'PCD3D_SM6'
            else None
        )
        if backend != expected:
            raise ValueError('Host validation backend differs from captured shader format')
        baseline = h.setting('baseline')
        variant = variant or h.setting('selected')
        for vid in dict.fromkeys((baseline, variant)):
            if h.get(vid)['status'] not in ('compiled', 'host_validated'):
                raise ValueError('Compile the reference and proposal before host validation')
            if h.get(vid)['result']['compilation'].get('artifact_encoding') != spec['artifact_encoding']:
                raise ValueError(
                    'Recompile the capture in a new experiment with plugin 0.11; legacy artifacts may be compressed'
                )

        def execute(vid, reference_id=None):
            context.cancellation.check()
            node = h.get(vid)
            compilation = Path(node['result']['artifact']).parent / 'compilation.json'
            saved = json.loads(compilation.read_text(encoding='utf-8-sig'))
            keys = (
                'compiled',
                'engine_version',
                'context_id',
                'candidate_sha256',
                'artifact_sha256',
                'bindings',
                'artifact_encoding',
                'output_hash',
            )
            if any(saved.get(k) != node['result']['compilation'].get(k) for k in keys):
                raise ValueError('Compilation receipt changed before host validation')
            directory = root / 'variants' / vid / ('validation-' + uuid.uuid4().hex[:12])
            record = {
                'id': uuid.uuid4().hex,
                'created': utc(),
                'workload_id': workload,
                'directory': str(directory),
                'reference_validation_id': reference_id,
                'requested_adapter': adapter,
                'state': 'error',
                'files': {},
                'receipt': None,
            }
            try:
                response = worker.run(
                    context,
                    {
                        'action': 'ValidateGlobal'
                        if workload in ('controlled_global_v1', 'controlled_runtime_global_v1')
                        else 'ValidateRaster',
                        'engine': str(engine),
                        'host_project': str(host_project),
                        'capture': str(root / 'capture'),
                        'candidate': str(h.source_dir(vid) / 'source.hlsl'),
                        'artifact': node['result']['artifact'],
                        'compilation': str(compilation),
                        'destination': str(directory),
                        'backend': backend,
                        'adapter': adapter,
                        'feature_level': 'sm5' if 'SM5' in shader_format else 'sm6',
                    },
                )
                if not response.get('ok'):
                    raise ValueError(response.get('error', 'Native host validation failed'))
                receipt = response['result']
                record['log'] = response['log']
                passed = _check_receipt(directory, receipt, capture, node, root / 'capture')
                record.update(state='passed' if passed else 'rejected_outputs', receipt=receipt)
                record['files'] = {
                    'validation.json': digest(directory / 'validation.json'),
                    **{c['output']: c['sha256'] for c in receipt['cases']},
                }
                for companion in receipt.get('companions', []):
                    record['files'].update(companion['files'])
            except Exception as exc:
                directory.mkdir(parents=True, exist_ok=True)
                write_json(directory / 'host-error.json', {'error': str(exc), 'type': type(exc).__name__})
                record['files'] = {'host-error.json': digest(directory / 'host-error.json')}
                record['error'] = str(exc)
                result = {**node['result'], 'host_validations': [*node['result'].get('host_validations', []), record]}
                h.finish(vid, node['status'], node['reason'], result)
                raise
            result = {**node['result'], 'host_validations': [*node['result'].get('host_validations', []), record]}
            h.finish(vid, node['status'], node['reason'], result)
            return record

        reference = execute(baseline)
        if reference['state'] != 'passed':
            raise ValueError('Original rejected by host workload; candidate was not tested')
        candidate = reference if variant == baseline else execute(variant, reference['id'])

        def comparison_error(message):
            directory = Path(candidate['directory'])
            write_json(directory / 'comparison-error.json', {'error': message})
            candidate.update(state='error', error=message)
            candidate['files']['comparison-error.json'] = digest(directory / 'comparison-error.json')
            node = h.get(variant)
            records = [candidate if r['id'] == candidate['id'] else r for r in node['result']['host_validations']]
            h.finish(variant, node['status'], node['reason'], {**node['result'], 'host_validations': records})
            raise ValueError(message)

        if (
            candidate['receipt']['hardware'] != reference['receipt']['hardware']
            or candidate['receipt']['backend'] != reference['receipt']['backend']
        ):
            comparison_error('Host validation hardware changed between reference and candidate')
        if any(candidate['receipt'].get(k) != reference['receipt'].get(k) for k in ('plugin_sha256', 'conditions')):
            comparison_error('Host validation environment changed between reference and candidate')
        if [c['artifact_sha256'] for c in candidate['receipt'].get('companions', [])] != [
            c['artifact_sha256'] for c in reference['receipt'].get('companions', [])
        ]:
            comparison_error('Raster companion changed between reference and candidate')
    return {
        'experiment': str(root),
        'variant': variant,
        'passed': candidate['state'] == 'passed',
        'validation': candidate,
        'report': unreal.report(root),
    }
