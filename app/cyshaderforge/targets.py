"""Stable execution-target identities and target-specific optimization hypotheses.

A *configuration* (``configuration_id``) is the exact environment of one
experiment: driver build, compiler, worker and CyShaderForge implementation
hashes. It changes with every software update, so evidence from an older
version of the same Quest never matches exactly.

A *target* is the stable part: platform, graphics API, shader format, GPU
vendor/family/model and device. Several configurations share one target, which
lets memory and the function library retrieve evidence recorded on the same
kind of hardware without pretending that a historical timing is current.
"""

from __future__ import annotations

import hashlib
import json
import re

VERSION = 'cysf.target/1'

VENDORS = {
    0x5143: 'qualcomm',
    0x10DE: 'nvidia',
    0x1002: 'amd',
    0x8086: 'intel',
    0x13B5: 'arm',
    0x1010: 'imagination',
    0x106B: 'apple',
}

# Tile-based deferred renderers: bandwidth and on-chip tile memory dominate.
TILE_BASED = {'qualcomm', 'arm', 'imagination', 'apple'}

# Unreal shader formats -> (platform, api). Unknown formats keep 'unknown'.
UNREAL_FORMATS = [
    (r'^SF_VULKAN_ES31_ANDROID', ('android', 'vulkan')),
    (r'^SF_VULKAN_ES31', ('unknown', 'vulkan')),
    (r'^SF_VULKAN_SM[56]', ('windows', 'vulkan')),
    (r'^GLSL_ES3_1_ANDROID', ('android', 'opengl_es')),
    (r'^PCD3D_(SM[56]|ES31)', ('windows', 'd3d12')),
    (r'^SF_METAL', ('apple', 'metal')),
]


def _vendor(hardware: dict, name: str) -> str:
    vendor = VENDORS.get(hardware.get('vendor_id'))
    if vendor:
        return vendor
    lowered = name.casefold()
    for needle, value in (
        ('adreno', 'qualcomm'),
        ('nvidia', 'nvidia'),
        ('geforce', 'nvidia'),
        ('rtx', 'nvidia'),
        ('radeon', 'amd'),
        ('amd', 'amd'),
        ('intel', 'intel'),
        ('mali', 'arm'),
        ('powervr', 'imagination'),
        ('apple', 'apple'),
    ):
        if needle in lowered:
            return value
    return 'unknown'


def _family(vendor: str, name: str) -> str:
    """Coarse GPU generation, e.g. 'adreno-7xx' for Adreno (TM) 740."""
    if vendor == 'qualcomm':
        match = re.search(r'adreno\D*(\d)\d\d', name, re.I)
        return f'adreno-{match[1]}xx' if match else 'adreno'
    if vendor == 'arm':
        match = re.search(r'mali-?\s*([GT])(\d+)', name, re.I)
        return f'mali-{match[1].lower()}{match[2]}' if match else 'mali'
    if vendor == 'nvidia':
        match = re.search(r'(?:rtx|gtx)\s*(\d{2})\d{2}', name, re.I)
        return f'nvidia-{match[1]}xx' if match else 'nvidia'
    if vendor == 'amd':
        match = re.search(r'rx\s*(\d)\d{3}', name, re.I)
        return f'amd-rx{match[1]}000' if match else 'amd'
    return vendor


def describe(context: dict) -> dict:
    """Derive the stable target from an experiment context (see memory.experiment_context)."""
    explicit = context.get('target_profile')
    environment = context.get('environment') or {}
    hardware = environment.get('hardware') or {}
    name = str(hardware.get('name') or '')
    execution = environment.get('execution_target') or {}
    device_props = execution.get('device') or {}
    android = environment.get('android')
    mode = context.get('mode', 'standalone')
    backend = str(context.get('backend') or '')

    shader_format = ''
    platform, api = 'unknown', 'unknown'
    if mode == 'unreal_host':
        shader_format = backend
        for pattern, value in UNREAL_FORMATS:
            if re.match(pattern, backend):
                platform, api = value
                break
    else:
        api = backend or str(hardware.get('backend') or 'unknown')
        if execution.get('kind') == 'android_adb' or str(environment.get('os', '')).startswith('Android'):
            platform = 'android'
        elif str(environment.get('os', '')).startswith('Windows'):
            platform = 'windows'
        shader_format = {'vulkan': 'spirv', 'd3d12': 'dxil'}.get(api, '')
    if android or device_props:
        platform = 'android'

    device = device_props.get('ro.product.model', '')
    if not device and isinstance(android, dict):
        device = android.get('model') or android.get('ro.product.model') or ''
    vendor = _vendor(hardware, name) if name else 'unknown'
    numeric = hardware.get('numeric_features') or {}
    target = {
        'platform': platform,
        'api': api,
        'shader_format': shader_format,
        'gpu_vendor': vendor,
        'gpu_family': _family(vendor, name) if name else 'unknown',
        'gpu_name': name,
        'device': device,
        'architecture': 'tile_based' if vendor in TILE_BASED else ('immediate' if vendor != 'unknown' else 'unknown'),
        'subgroup_size': hardware.get('subgroup_size'),
        'float16': numeric.get('float16'),
    }
    if isinstance(explicit, dict):
        # A declared profile (e.g. Unreal rendering settings) refines, never replaces, the observation.
        for key, value in explicit.items():
            if key == 'rendering' or target.get(key) in ('', 'unknown', None):
                target[key] = value
    target['id'] = target_id(target)
    return target


IDENTITY_KEYS = ('platform', 'api', 'shader_format', 'gpu_vendor', 'gpu_family', 'gpu_name', 'device')


def target_id(target: dict) -> str:
    """Hash only stable identity fields; drivers and software versions are excluded."""
    value = [VERSION] + [target.get(k) or '' for k in IDENTITY_KEYS]
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()


def label(target: dict) -> str:
    parts = [
        target.get('device') or target.get('gpu_name') or target.get('gpu_family'),
        target.get('api'),
        target.get('platform'),
    ]
    return ' / '.join(p for p in parts if p and p != 'unknown') or 'unknown target'


def guidance(target: dict, stage: str = '') -> dict:
    """Hypotheses worth testing on this target. Never a claim: every one must be measured."""
    notes = []
    tile = target.get('architecture') == 'tile_based'
    pixel = stage in ('pixel', '')
    if tile:
        notes.append(
            'Tile-based GPU: external memory bandwidth is usually the scarce resource. Fewer or narrower texture/buffer fetches and less render-target traffic tend to matter more than ALU count.'
        )
        if pixel:
            notes.append(
                'discard/clip, depth writes from the pixel shader and alpha-test patterns can defeat early/low-resolution depth rejection on tile-based GPUs; moving or removing them changes coverage and must stay output-identical.'
            )
    if target.get('gpu_vendor') == 'qualcomm':
        notes.append(
            'Adreno: FP16 ALU throughput is roughly double FP32. Precision reduction is only allowed when the project permits precision changes and tolerances cover the error.'
        )
        notes.append(
            'Adreno: large uniform branches are cheap, divergent ones are not; specialising paths that are constant for a whole draw (permutation or static condition) is a strong candidate; the recorded Beyond Quest 3 trial measured its largest gain this way, on that workload only.'
        )
    if target.get('gpu_vendor') in ('nvidia', 'amd'):
        notes.append(
            'Desktop immediate-mode GPU: register pressure and occupancy often limit throughput; shorter live ranges and fewer simultaneously live texture results can help.'
        )
    if target.get('subgroup_size'):
        notes.append(
            f"Reported subgroup size: {target['subgroup_size']}; wave-size assumptions must not be hard-coded beyond this device."
        )
    rendering = target.get('rendering') or {}
    if rendering.get('mobile_multiview') or rendering.get('instanced_stereo'):
        notes.append(
            'Stereo multiview: the pixel shader runs once per eye. Work that is identical for both eyes is a candidate for hoisting only when the view index provably does not affect it.'
        )
    if rendering.get('msaa_samples', 1) and rendering.get('msaa_samples', 1) > 1:
        notes.append(
            f"MSAA x{rendering['msaa_samples']}: per-sample shading must not be introduced; keep SV_SampleIndex/coverage usage unchanged."
        )
    return {
        'target': label(target),
        'target_id': target.get('id'),
        'hypotheses': notes,
        'scope': 'Target heuristics to prioritise experiments; they are not measurements and transfer no gain.',
    }
