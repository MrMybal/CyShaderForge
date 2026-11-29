"""Generate identical-input Material evaluation projects for the existing SDK/CLI.

UE 5.5 HLSL layout adapter: native CalcPixelMaterialInputs and helpers are retained.
Controlled inputs replace engine bindings. This is not a native scene renderer.
"""

import argparse
import hashlib
import json
import math
import random
import re
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cyshaderforge.backend import find_spirv_dxc
from cyshaderforge.project import (
    ROOT,
    _hlsl_code_only,
    _precision_uses,
    _approximate_calls,
    write_json,
    load_project,
    check_source,
)
from cyshaderforge.resources import FORMATS, SCALARS, element_count

VERTEX = """struct V {float4 Position:SV_Position;float2 UV:TEXCOORD0;};
V MainVS(uint id:SV_VertexID) {V v;v.UV=float2((id<<1)&2,id&2);v.Position=float4(v.UV*float2(2,-2)+float2(-1,1),0,1);return v;}
"""

# (uv scale, uv offset, scalar, time, facing, constant-buffer mode, texture mode).
# A Material whose own math is undefined on one of these sets (e.g. log(0))
# rejects its reference; rerun with fewer --edge-cases and record why.
EDGE_CASES = [
    (1, 0, 1, 0, 1, 0, 0),
    (1, 0, 1, 1, 1, 1, 1),
    (2, 0.5, 1, 0.5, -1, 'alternate', 'checker'),
    (8, 0.25, 8, 1000, 1, 8, 'gradient'),
]


def captured_compile_context(capture, metadata):
    """Preserve the actual target and Material LWC define, without guessing defaults."""
    capture = Path(capture)
    defines = capture.parent / 'defines.txt'
    values = []
    if defines.is_file():
        values = re.findall(
            r'^(?://\s*)?#define\s+MATERIAL_LWC_ENABLED\s+([01])\s*$', defines.read_text(encoding='utf-8-sig'), re.M
        )
    if len(set(values)) > 1:
        raise ValueError('Conflicting captured MATERIAL_LWC_ENABLED values')
    return {
        'producer': 'CyShaderForge.UnrealMaterialReplay',
        'capture_context_id': metadata.get('context_id'),
        'capture_sha256': hashlib.sha256(capture.read_bytes()).hexdigest(),
        'native_source_sha256': metadata.get('files', {}).get(metadata.get('source', 'source.hlsl')),
        'shader_format': metadata.get('compiler_context', {}).get('shader_format'),
        'material_lwc_enabled': bool(int(values[0])) if values else None,
        'defines_sha256': hashlib.sha256(defines.read_bytes()).hexdigest() if defines.is_file() else None,
        'scope': 'Controlled generated Material evaluation; captured LWC setting retained. Helper names alone do not prove executed LWC arithmetic.',
    }


def prepare(capture, dest, dxc, inspector, edge_cases=4, *, bind_material_collection0=False, camera_origin=None):
    """Create a bounded pixel-evaluation bundle from a verified native capture."""
    from cyshaderforge.unreal import load_capture

    capture = Path(capture).resolve()
    metadata = load_capture(capture.parent)
    compile_context = captured_compile_context(capture, metadata)
    if metadata['selection']['stage'] != 'pixel':
        raise ValueError('Select a captured pixel shader containing generated Material evaluation')
    if dest.exists():
        raise ValueError('Choose a new replay destination')
    DXC, INSPECT = dxc, inspector
    dest.mkdir(exist_ok=True, parents=True)
    native = (capture.parent / metadata['source']).read_text(encoding='utf-8-sig')
    if 'void CalcPixelMaterialInputs(' not in native:
        raise ValueError('Generated CalcPixelMaterialInputs is missing')

    def cb(m):
        fields = m[2].strip().split(';')
        if bind_material_collection0 and m[1] == 'MaterialCollection0':
            return 'cbuffer CysfCollection0 : register(b2,space1) {' + m[2] + '};'
        return '\n'.join(
            ('cbuffer CysfMaterial : register(b0,space1) {' + f.strip() + ';};')
            if 'Material_PreshaderBuffer' in f
            else 'static ' + f.strip() + ';'
            for f in fields
            if f.strip()
        )

    source = native
    attachments = []
    for m in re.finditer(r'(?:\[\[vk::input_attachment_index\(\d+\)\]\]\s*)?SubpassInput<([^>]+)>\s+(\w+)\s*;', source):
        attachments.append((m.start(), m.end(), m[1], m[2]))
    for a, b, t, n in reversed(attachments):
        source = source[:a] + f'Texture2D<{t}> {n};' + source[b:]
        source = re.sub(re.escape(n) + r'\.SubpassLoad\(\s*\)', n + '.Load(int3(uint2(CysfPixelCoord),0))', source)
    attachment_names = {name for _, _, _, name in attachments}
    if attachments:
        source = 'static float2 CysfPixelCoord;\n' + source
    source = re.sub(r'cbuffer\s+(\w+)\s*\{([^{}]*)\}', cb, source)
    # Register only top-level declarations, never helper arguments or structure fields.
    clean = re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/', lambda m: re.sub(r'[^\r\n]', ' ', m[0]), source)
    depth = 0
    depths = []
    for ch in clean:
        depths.append(depth)
        depth += (ch == '{') - (ch == '}')
    declarations = []
    integer_texture_formats = {}
    indices = {'t': 0, 's': 0}
    pattern = r'(?m)^\s*((?:Texture(?:1D|2D|3D|Cube)(?:Array)?|StructuredBuffer|Buffer|ByteAddressBuffer)(?:\s*<[^;{}]+>)?|SamplerState|SamplerComparisonState)\s+(\w+)\s*;'
    for m in re.finditer(pattern, clean):
        if depths[m.start()] != 0:
            continue
        integer_texture = re.fullmatch(
            r'Texture(?:1D|2D|3D|Cube)(?:Array)?\s*<\s*(uint|int)([1-4]?)\s*>', m[1]
        )
        if integer_texture:
            channels = ('r', 'rg', 'rgba', 'rgba')[int(integer_texture[2] or '1') - 1]
            suffix = '32_uint' if integer_texture[1] == 'uint' else '32_sint'
            integer_texture_formats[m[2]] = channels + suffix
        kind = 's' if m[1].startswith('Sampler') else 't'
        i = indices[kind]
        indices[kind] += 1
        declarations.append(
            (m.start(), m.end(), source[m.start() : m.end() - 1] + f' : register({kind}{i % 32},space{1 + i // 32});')
        )
    for start, end, value in reversed(declarations):
        source = source[:start] + value + source[end:]
    texmatch = re.search(r'struct FMaterialPixelParameters\s*\{([\s\S]*?)\n\}', source)
    ntex = re.search(r'float2 TexCoords\[(\d+)\]', texmatch[1])
    ntex = int(ntex[1]) if ntex else 0
    assignments = ''
    for i in range(ntex):
        assignments += f' P.TexCoords[{i}]=Input.UV*CysfInputs[0].xy+CysfInputs[0].zw+float2({i}*.07,{i}*.11);\n'
    globals_assign = ''
    for name, val in {
        'View_InvDeviceZToWorldZTransform': 'float4(0,0,1,0)',
        'View_GameTime': 'CysfInputs[3].x',
        'View_RealTime': 'CysfInputs[3].x',
        'View_PrevGameTime': 'CysfInputs[3].x-.016',
        'View_PrevRealTime': 'CysfInputs[3].x-.016',
        'View_DeltaTime': '.016',
        'View_MaterialTextureMipBias': '0',
        'View_OneOverPreExposure': '1',
        'View_PreExposure': '1',
        'View_TemporalAAParams': 'float4(0,CysfInputs[3].y,0,0)',
        'View_ViewSizeAndInvSize': 'float4(16,16,1./16,1./16)',
        'View_BufferSizeAndInvSize': 'float4(16,16,1./16,1./16)',
        'View_ScreenPositionScaleBias': 'float4(.5,-.5,.5,.5)',
    }.items():
        if re.search(r'\b' + name + r'\s*;', source):
            globals_assign += f' {name}={val};\n'
    for m in re.finditer(r'(?m)^static (float([3-4])x([3-4]))\s+((?:View|Primitive)_\w+)\s*;', source):
        typ, rows, cols, name = m.groups()
        values = ','.join('1' if i == j else '0' for i in range(int(rows)) for j in range(int(cols)))
        globals_assign += f' {name}={typ}({values});\n'
    for name, val in {
        'Primitive_InvNonUniformScale': 'float3(1,1,1)',
        'Primitive_ObjectWorldPositionHighAndRadius': 'float4(0,0,0,1)',
        'Primitive_ObjectWorldPositionLowAndMinDrawDistance': 'float4(CysfInputs[4].xyz,0)',
        'Primitive_ActorWorldPositionHighAndMaxWPOExtent': 'float4(0,0,0,1)',
        'Primitive_ActorWorldPositionLow': 'CysfInputs[4].xyz',
        'Primitive_ObjectBoundsX': 'float4(1,0,0,0)',
        'Primitive_ObjectBoundsY': 'float4(0,1,0,0)',
        'Primitive_ObjectBoundsZ': 'float4(0,0,1,0)',
    }.items():
        if re.search(r'\b' + name + r'\s*;', source):
            globals_assign += f' {name}={val};\n'
    globals_assign += ' ResolvedView=ResolveView();\n'
    if attachments:
        globals_assign += ' CysfPixelCoord=Input.Position.xy;\n'
    lwc_assignments = ''
    if re.search(r'\bFLWCMatrix\s+InstanceToWorld\s*;', source):
        lwc_assignments += ' P.LWCData.InstanceToWorld=P.LWCData.LocalToWorld;\n'
    if re.search(r'\bFLWCInverseMatrix\s+WorldToInstance\s*;', source):
        lwc_assignments += ' P.LWCData.WorldToInstance=P.LWCData.WorldToLocal;\n'
    if camera_origin is not None:
        camera_origin = tuple(float(value) for value in camera_origin)
        if len(camera_origin) != 3 or not all(map(math.isfinite, camera_origin)):
            raise ValueError('Camera origin must contain three finite coordinates')
        if not re.search(r'\bFLWCVector3\s+WorldCameraOrigin\s*;', source):
            raise ValueError('The captured material does not expose an LWC camera origin')
        origin = ','.join(map(repr, camera_origin))
        lwc_assignments += f' P.LWCData.WorldCameraOrigin.Offset=float3({origin});\n'
    wrapper = (
        '''
cbuffer CysfReplay : register(b1,space1) {float4 CysfInputs[8];};
RWStructuredBuffer<float4> CysfOutputs : register(u0,space1);
struct CysfVertex {float4 Position:SV_Position;float2 UV:TEXCOORD0;};
float4 CysfMain(CysfVertex Input):SV_Target0 {
 FMaterialPixelParameters P=MakeInitializedMaterialPixelParameters();
'''
        + assignments
        + globals_assign
        + '''
 P.SvPosition=Input.Position;P.ScreenPosition=float4(Input.UV*2-1,.5,1);P.ViewBufferUV=Input.UV;
 P.CameraVector=normalize(CysfInputs[1].xyz);P.TwoSidedSign=CysfInputs[1].w;
 P.VertexColor=CysfInputs[2];P.UnMirrored=1;P.AOMaterialMask=1;
 P.WorldNormal=float3(0,0,1);P.WorldTangent=float3(1,0,0);P.ReflectionVector=float3(0,0,1);
 P.TangentToWorld=float3x3(CysfInputs[5].xyz,CysfInputs[6].xyz,CysfInputs[7].xyz);
 P.WorldTangent=CysfInputs[5].xyz;P.WorldNormal=CysfInputs[7].xyz;
 P.AbsoluteWorldPosition.High=float3(Input.UV*CysfInputs[4].xy,CysfInputs[4].z);P.AbsoluteWorldPosition.Low=0;
 P.WorldPosition_NoOffsets=P.AbsoluteWorldPosition;
 P.WorldPosition_CamRelative=P.AbsoluteWorldPosition.High;
 P.WorldPosition_NoOffsets_CamRelative=P.AbsoluteWorldPosition.High;
 P.LWCData.AbsoluteWorldPosition.Tile=0;P.LWCData.AbsoluteWorldPosition.Offset=P.AbsoluteWorldPosition.High;
 P.LWCData.WorldPosition_NoOffsets=P.LWCData.AbsoluteWorldPosition;
 P.LWCData.LocalToWorld.M=float4x4(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1);
 P.LWCData.WorldToLocal.M=P.LWCData.LocalToWorld.M;
'''
        + lwc_assignments
        + '''
 P.Particle.Color=P.VertexColor;P.Particle.RelativeTime=CysfInputs[3].z;P.Particle.Size=float2(1,1);
 P.Particle.DynamicParameter=float4(1,1,1,1);P.Particle.MotionBlurFade=1;
 P.PerInstanceRandom=CysfInputs[3].w;
 FPixelMaterialInputs M=(FPixelMaterialInputs)0;
 CalcPixelMaterialInputs(P,M);
 uint id=(uint(Input.Position.y)*16+uint(Input.Position.x))*10;
 CysfOutputs[id+0]=float4(M.BaseColor,M.Opacity);
 CysfOutputs[id+1]=float4(M.EmissiveColor,M.OpacityMask);
 CysfOutputs[id+2]=float4(M.Normal,M.Roughness);
 CysfOutputs[id+3]=float4(M.Tangent,M.Metallic);
 CysfOutputs[id+4]=M.Subsurface;
 CysfOutputs[id+5]=float4(M.Refraction,M.Specular);
 CysfOutputs[id+6]=float4(M.AmbientOcclusion,M.Anisotropy,M.PixelDepthOffset,M.SurfaceThickness);
 CysfOutputs[id+7]=float4(M.Displacement,float(M.ShadingModel),float(M.FrontMaterial.Dummy),0);
 CysfOutputs[id+8]=float4(P.WorldNormal,0);
 CysfOutputs[id+9]=float4(P.ReflectionVector,0);
 return float4(M.BaseColor,M.Opacity);
}
'''
    )
    source += wrapper
    (dest / 'original.hlsl').write_text(source, encoding='utf8')
    (dest / 'vertex.hlsl').write_text(VERTEX, encoding='utf8')
    args = [
        str(DXC),
        str(dest / 'original.hlsl'),
        '-T',
        'ps_6_0',
        '-E',
        'CysfMain',
        '-spirv',
        '-fspv-target-env=vulkan1.2',
        '-fvk-use-dx-layout',
        '-HV',
        '2021',
        '-Gis',
        '-O3',
        '-Fo',
        str(dest / 'probe.spv'),
    ]
    for space in range(1, 5):
        for kind, offset in [('t', 0), ('u', 32), ('b', 64), ('s', 96)]:
            args += ['-fvk-' + kind + '-shift', str(offset), str(space)]
    run = subprocess.run(args, capture_output=True, text=True, encoding='utf8', errors='replace')
    write_json(
        dest / 'compile-probe.json',
        {'command': args, 'returncode': run.returncode, 'stdout': run.stdout, 'stderr': run.stderr},
    )
    if run.returncode:
        raise RuntimeError(run.stderr[-2400:])
    reflection = json.loads(
        subprocess.check_output([str(INSPECT), str(dest / 'probe.spv')], text=True, encoding='utf8')
    )
    write_json(dest / 'reflection.json', reflection)
    resources = []
    for bind in reflection['bindings']:
        typ = bind['descriptor_type']
        r = {'name': bind['name'].removeprefix('type.'), 'space': bind['set']}
        if bind['count'] != 1:
            raise ValueError('Descriptor array requires explicit adapter: ' + bind['name'])
        if typ == 0:
            r.update(type='sampler', kind='sampler', register=bind['binding'] - 96, filter='linear', address='repeat')
        elif typ == 2:
            dim = {0: '1d', 1: '2d', 2: '3d', 3: 'cube'}[bind['image_dim']]
            extent = [16, 16, 1] if r['name'] in attachment_names else [8, 1 if dim == '1d' else 8, 8 if dim == '3d' else 1]
            r.update(
                type='texture',
                kind='srv',
                register=bind['binding'],
                dimension=dim,
                extent=extent,
                layers=6 if dim == 'cube' else 1,
                format=integer_texture_formats.get(r['name'], 'rgba32_float'),
            )
            if bind['image_arrayed']:
                r['layers'] *= 2
            if bind['image_ms']:
                raise ValueError('Multisampled input requires adapter')
        elif typ == 6:
            r.update(
                type='constant_buffer',
                kind='cbv',
                register=bind['binding'] - 64,
                byte_size=bind['block']['padded_size'],
            )
        elif typ == 7 and 'CysfOutputs' in r['name']:
            r.update(
                type='structured_buffer',
                kind='uav',
                register=bind['binding'] - 32,
                dtype='float32',
                components=4,
                count=2560,
            )
        else:
            raise ValueError('Native input not adapted: ' + str(bind['name']) + ' type ' + str(typ))
        resources.append(r)
    tests = []
    if type(edge_cases) is not int or not 0 <= edge_cases <= len(EDGE_CASES):
        raise ValueError(f'edge_cases must be 0..{len(EDGE_CASES)}')
    # The first four sets are unchanged so earlier replays stay reproducible.
    # Edge sets probe the input domain: zero/one/negative/large preshader values,
    # constant, checkerboard and gradient textures, back faces and large times.
    cases = [
        (1, 0, 1, 0, 1, None, None),
        (4, 0.17, 0.5, 0.25, 1, None, None),
        (0.125, -0.2, 2, 3.5, 1, None, None),
        (16, 0.93, 0.1, 17, -1, None, None),
    ] + EDGE_CASES[:edge_cases]
    for ci, (uvscale, offset, scalar, time, face, cb_mode, tex_mode) in enumerate(cases):
        buffers = {}
        case_dir = dest / f'inputs/{ci}'
        case_dir.mkdir(parents=True, exist_ok=True)
        for ri, r in enumerate(resources):
            name = r['name']
            typ = r['type']
            if typ == 'sampler':
                continue
            p = case_dir / (name + '.bin')
            if name == 'CysfReplay':
                floats = [
                    uvscale,
                    uvscale,
                    offset,
                    -offset,
                    0.1,
                    0.2,
                    1,
                    face,
                    0.2 + 0.2 * ci,
                    0.7,
                    0.4,
                    1,
                    time,
                    ci % 8,
                    0.25,
                    0.3,
                    10 + ci * 5,
                    10 - ci,
                    1 + ci,
                    0,
                ] + list(
                    [
                        (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0),
                        (0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0),
                        (1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0),
                        (
                            0.70710678,
                            0.70710678,
                            0,
                            0,
                            -0.40824829,
                            0.40824829,
                            0.81649658,
                            0,
                            0.57735027,
                            -0.57735027,
                            0.57735027,
                            0,
                        ),
                    ][ci % 4]
                )
                data = struct.pack('<32f', *floats)
            elif typ == 'constant_buffer':
                words = r['byte_size'] // 4
                if cb_mode is None:
                    values = [scalar * (0.4 + ((wi * 13 + ci * 7) % 19) / 10) for wi in range(words)]
                elif cb_mode == 'alternate':
                    values = [(-1.0 if wi % 2 else 1.0) * scalar for wi in range(words)]
                else:
                    values = [float(cb_mode)] * words
                data = struct.pack('<' + 'f' * words, *values)
            elif typ == 'texture':
                rng = random.Random(1000 + ri * 31 + ci)
                values = []
                texture_format = FORMATS[r['format']]
                channels, dtype = texture_format['components'], texture_format['dtype']
                count = element_count(r, {'count': 256})
                for ti in range(count):
                    if name in attachment_names and 'Depth' in name and dtype == 'float32':
                        # Keep synthetic device depth inside the perspective projection's domain.
                        depth_value = 0.25 + 0.5 * ((ti + ci * 7) % count) / max(count - 1, 1)
                        values.extend([depth_value] * channels)
                    elif dtype != 'float32':
                        if tex_mode is None:
                            minimum = -3 if dtype == 'int32' else 0
                            values.extend(rng.randrange(minimum, 4) for _ in range(channels))
                        elif tex_mode == 'checker':
                            values.extend([(ti + ti // 8) % 2] * channels)
                        elif tex_mode == 'gradient':
                            values.extend([ti * 3 // max(count - 1, 1)] * channels)
                        else:
                            values.extend([int(tex_mode)] * channels)
                    elif tex_mode is None:
                        values.extend(0.1 + 0.8 * rng.random() for _ in range(channels))
                    elif tex_mode == 'checker':
                        values.extend([float((ti + ti // 8) % 2)] * channels)
                    elif tex_mode == 'gradient':
                        values.extend([ti / max(count - 1, 1), 1 - ti / max(count - 1, 1), 0.5, 1.0][:channels])
                    else:
                        values.extend([float(tex_mode)] * channels)
                data = struct.pack(f'<{len(values)}{SCALARS[dtype]}', *values)
            else:
                buffers[name] = {'generator': 'fill', 'value': 0}
                continue
            p.write_bytes(data)
            buffers[name] = {'file': p.relative_to(dest).as_posix()}
        tests.append({'id': f'input-{ci}', 'count': 256, 'constants': [], 'buffers': buffers})
    code = _hlsl_code_only(source)
    project = {
        'schemaVersion': 2,
        'name': 'Unreal Material generated evaluation / ' + dest.name,
        'backend': 'vulkan',
        'source': {
            'file': 'original.hlsl',
            'entry': 'CysfMain',
            'profile': 'ps_6_0',
            'options': ['-O3'],
            'dependencies': [],
        },
        'resources': resources,
        'pipeline': {
            'type': 'graphics',
            'stages': {
                'vertex': {
                    'file': 'vertex.hlsl',
                    'entry': 'MainVS',
                    'profile': 'vs_6_0',
                    'options': ['-O3'],
                    'dependencies': [],
                }
            },
            'draw': {'vertex_count': 3, 'instance_count': 1, 'topology': 'triangle_list'},
            'attributes': [],
            'targets': [{'name': 'Frame', 'format': 'rgba32_float', 'extent': [16, 16]}],
        },
        'tests': tests,
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {
            'allow_precision_change': False,
            'allow_approximation': False,
            'allow_thread_group_change': False,
            'preserved_precision_uses': _precision_uses(code),
            'preserved_intrinsic_calls': _approximate_calls(code),
        },
        'benchmark': {
            'cases': ['input-0'],
            'warmup': 8,
            'repetitions': 11,
            'rounds': 2,
            'max_cv': 0.15,
            'min_gain': 0.03,
        },
    }
    project['integration'] = compile_context
    write_json(dest / 'project.cysf.json', project)
    load_project(dest / 'project.cysf.json')
    check_source(project, dest)
    write_json(
        dest / 'replay-origin.json',
        {
            'edge_cases': [c[5:] for c in EDGE_CASES[:edge_cases]],
            'capture': str(capture.resolve()),
            'capture_sha256': hashlib.sha256(capture.read_bytes()).hexdigest(),
            'native_source_sha256': hashlib.sha256((capture.parent / metadata['source']).read_bytes()).hexdigest(),
            'selection': metadata['selection'],
            'input_scope': f'Four synthetic identical-input sets plus {edge_cases} domain edge sets, with distinct preshader components, four surface orientations, initialized ResolvedView, UV footprints, texture values, preshader values, view time, vertex color and facing. Full generated CalcPixelMaterialInputs and helpers, no native lighting/scene replay.',
            'adapted_subpass_inputs': [n for a, b, t, n in attachments],
            'camera_origin': camera_origin,
            'outputs': 'All scalar Material attributes plus post-evaluation normal/reflection state, 256 pixels. No precision changes, zero numeric tolerance.',
        },
    )
    return project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True, help='Verified native capture.json')
    parser.add_argument('--destination', type=Path, required=True, help='New project directory')
    parser.add_argument('--inspector', type=Path, default=ROOT / 'runtime/build/Release/cysf-spirv-inspect.exe')
    parser.add_argument(
        '--bind-material-collection0',
        action='store_true',
        help='Expose MaterialCollection0 as a controlled constant-buffer input',
    )
    parser.add_argument('--camera-origin', nargs=3, type=float, metavar=('X', 'Y', 'Z'),
                        help='World-space camera origin for a camera-dependent replay')
    parser.add_argument(
        '--edge-cases',
        type=int,
        default=4,
        choices=range(0, len(EDGE_CASES) + 1),
        help='Domain edge input sets added to the four seeded sets (default 4)',
    )
    args = parser.parse_args()
    if not args.inspector.is_file():
        parser.error('Build the cysf-spirv-inspect CMake target first')
    project = prepare(
        args.capture,
        args.destination.resolve(),
        find_spirv_dxc(),
        args.inspector.resolve(),
        args.edge_cases,
        bind_material_collection0=args.bind_material_collection0,
        camera_origin=args.camera_origin,
    )
    print(
        json.dumps(
            {
                'project': str(args.destination.resolve() / 'project.cysf.json'),
                'tests': [test['id'] for test in project['tests']],
                'scope': 'Generated Material evaluation with synthetic identical inputs; native scene qualification is separate.',
            }
        )
    )


if __name__ == '__main__':
    main()
