"""Public coverage, separate from hardware availability and validation evidence."""

from .resources import FORMATS
from .pipeline import RAY_STAGES


def describe(backend, hardware):
    graphics = hardware.get('graphics_features', {})
    stages = []
    for name in [
        'compute',
        'vertex',
        'pixel',
        'geometry',
        'hull',
        'domain',
        'mesh',
        'amplification',
        'raygeneration',
        'miss',
        'closesthit',
        'anyhit',
        'intersection',
        'callable',
    ]:
        executable = (
            name == 'compute'
            or bool(graphics.get(name, False))
            or (name in RAY_STAGES and bool(hardware.get('ray_tracing', {}).get('ray_pipeline', False)))
        )
        stages.append(
            {
                'stage': name,
                'compilation': True,
                'execution': executable,
                'validation': executable,
                'benchmark': executable,
                'scope': 'Project fixtures and supported pipeline/resource contract'
                if executable
                else 'Mesh/task replay unavailable on selected GPU'
                if name in ('mesh', 'amplification')
                else 'Dedicated ray pipeline unavailable on selected GPU',
            }
        )
    return {
        'schemaVersion': 1,
        'backend': backend,
        'hardware': hardware,
        'stages': stages,
        'resources': [
            'structured_buffer',
            'byte_address_buffer',
            'typed_buffer',
            'constant_buffer',
            'texture',
            'sampler',
            'vertex_buffer',
            'index_buffer',
            'acceleration_structure',
        ],
        'texture_dimensions': ['1d', '2d', '3d', 'cube', 'arrays'],
        'formats': list(FORMATS),
        'descriptor_arrays': {
            'bounded': True,
            'indexing': 'constant or dynamically uniform; every element must have a fixture',
            'nonuniform_bindless': False,
        },
        'compute_sequences': {
            'passes_min': 2,
            'passes_max': 16,
            'persistent_gpu_resources': True,
            'global_storage_barrier_between_passes': True,
            'total_and_per_pass_gpu_timestamps': True,
        },
        'ray_query': {
            'hardware_available': hardware.get('ray_tracing', {}).get('ray_query', False),
            'execution': hardware.get('ray_tracing', {}).get('ray_query', False),
            'scope': 'Inline RayQuery in supported compute/raster stages; static opaque non-indexed float3 triangles, transformed instances, masks',
        },
        'ray_pipeline': {
            'execution': bool(hardware.get('ray_tracing', {}).get('ray_pipeline', False)),
            'stages': list(RAY_STAGES),
            'geometry': [
                'static triangles with optional uint16/uint32 indices',
                'static AABBs with intersection shader',
            ],
            'hit_groups_max_contract': 32,
            'hit_records_max_contract': 64,
            'miss_records_max_contract': 32,
            'callable_records_max': 32,
            'local_root_arguments': True,
            'local_record_data': 'up to 32 densely packed uint32 values per record; DXR local root constants / Vulkan ShaderRecordBufferKHR',
            'scope': 'Named single-entry libraries; multiple shader tables and instance offsets; common global resources; direct 3D ray dispatch and GPU timestamps',
        },
        'raster_states': {
            'color_attachments_max_contract': 8,
            'color_blending': 'per attachment, device checked',
            'write_masks': True,
            'depth_formats': ['d32_float', 'd32_float_s8_uint'],
            'depth_stencil_tests': True,
            'single_sample_depth_stencil_readback': True,
            'sample_counts_contract': [1, 2, 4, 8],
            'sample_count_support': 'checked per device, format and usage',
            'alpha_to_coverage': True,
            'timing': 'draw and write completion; clears, color resolve and readback excluded',
        },
        'limits': [
            'Every format/usage and numeric feature is checked on the selected device',
            'MSAA depth/stencil readback and shader stencil-reference export are not implemented; MSAA depth/stencil tests are supported',
            'Nonuniform/bindless descriptors, append/consume counters, dynamic/multi-geometry ray scenes and local shader record descriptors require extensions',
            'Multi-pass replay currently supports compute sequences with one shared descriptor layout and final outputs; graphics/compute mixing requires an extension',
            'Unreal material/cook connector and Android/Quest remain separate host integrations',
        ],
        'scope': 'Implemented paths describe empirical validation on supplied tests; compilation alone is never equivalence or a measured gain',
    }
