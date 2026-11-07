"""Pipeline context shared by compilation, replay, validation and host connectors."""

from pathlib import Path
from .resources import FORMATS

STAGES = {
    'cs': 'compute',
    'vs': 'vertex',
    'ps': 'pixel',
    'gs': 'geometry',
    'hs': 'hull',
    'ds': 'domain',
    'ms': 'mesh',
    'as': 'amplification',
    'lib': 'library',
}
RAY_STAGES = ('raygeneration', 'miss', 'closesthit', 'anyhit', 'intersection', 'callable')


def stage(source):
    return source.get('stage', STAGES[source['profile'].split('_')[0]])


def graphics(project):
    return project.get('pipeline', {}).get('type') == 'graphics'


def compute_sequence(project):
    return project.get('pipeline', {}).get('type') == 'compute_sequence'


def raytracing(project):
    return project.get('pipeline', {}).get('type') == 'raytracing'


def mesh_pipeline(project):
    return graphics(project) and ('mesh' in project['pipeline']['stages'] or stage(project['source']) == 'mesh')


def compile_only(project):
    return project.get('purpose') == 'compile'


def sources(project):
    result = [project['source']]
    result.extend(project.get('pipeline', {}).get('stages', {}).values())
    result.extend(project.get('pipeline', {}).get('shaders', {}).values())
    result.extend(p['source'] for p in project.get('pipeline', {}).get('passes', []) if 'source' in p)
    return result


def source_files(project):
    return list(dict.fromkeys(f for s in sources(project) for f in [s['file'], *s.get('dependencies', [])]))


def same_program(candidate, reference):
    """Compare executable content and linked entry identities, independent of artifact paths."""

    def signature(compiled):
        if not compiled.get('sha256') or not compiled.get('format'):
            return None
        stages = compiled.get('pipeline', {}).get('stages', {})
        if any(not item.get('sha256') for item in stages.values()):
            return None
        return (
            compiled['format'],
            compiled['sha256'],
            tuple(
                (name, item['sha256'], item.get('entry'), item.get('profile')) for name, item in sorted(stages.items())
            ),
        )

    value = signature(candidate)
    return value is not None and value == signature(reference)


def same_executable(candidate, reference):
    """Like same_program, but SPIR-V modules that differ only in debug names/lines match.

    Only the main module has static metrics; linked stages must still be byte-identical.
    """
    if same_program(candidate, reference):
        return True
    if not candidate or not reference or candidate.get('format') != 'spv' or reference.get('format') != 'spv':
        return False
    a = (candidate.get('spirv_metrics') or {}).get('normalized_sha256')
    b = (reference.get('spirv_metrics') or {}).get('normalized_sha256')
    if not a or a != b:
        return False
    stages = lambda c: tuple(
        (n, i.get('sha256'), i.get('entry'), i.get('profile'))
        for n, i in sorted(c.get('pipeline', {}).get('stages', {}).items())
    )
    if any(s[1] is None for s in stages(candidate)):
        return False
    return stages(candidate) == stages(reference)


def color_targets(pipeline):
    return pipeline.get('targets', [pipeline['target']] if 'target' in pipeline else [])


def output_resources(project):
    result = [r for r in project['resources'] if r['kind'] == 'uav']
    if graphics(project):
        p = project['pipeline']
        for target in color_targets(p):
            result.append(
                {
                    'name': target['name'],
                    'type': 'texture',
                    'kind': 'target',
                    'dimension': '2d',
                    'extent': [*target['extent'], 1],
                    'format': target['format'],
                }
            )
        depth = p.get('depth_stencil', {})
        for key, fmt in [('depth_output', 'r32_float'), ('stencil_output', 'r8_uint')]:
            if key in depth:
                result.append(
                    {
                        'name': depth[key],
                        'type': 'texture',
                        'kind': 'target',
                        'dimension': '2d',
                        'extent': [*color_targets(p)[0]['extent'], 1],
                        'format': fmt,
                    }
                )
    return result


def validate_pipeline(project):
    s = stage(project['source'])
    for source in sources(project):
        if 'stage' in source and (not source['profile'].startswith('lib_') or source['stage'] not in RAY_STAGES):
            raise ValueError('Explicit source.stage requires a ray shader library profile')
    if compile_only(project):
        return
    if raytracing(project):
        from .ray_contract import layout

        layout(project)
        return
    if compute_sequence(project):
        p = project['pipeline']
        names = [v['name'] for v in p['passes']]
        if len(set(names)) != len(names) or p['selected_pass'] not in names:
            raise ValueError('Compute passes require unique names and an existing selected_pass')
        if any(r['kind'] in ('vertex', 'index') for r in project['resources']):
            raise ValueError('Compute sequences cannot bind IA vertex/index resources')
        for v in p['passes']:
            if ('source' in v) == (v['name'] == p['selected_pass']):
                raise ValueError('Only the selected pass omits source; its source is project.source')
            if 'groups' in v and 'elements' in v:
                raise ValueError('A pass chooses groups or elements')
        if any(stage(v) != 'compute' for v in sources(project)):
            raise ValueError('Compute sequences require compute shader profiles')
        return
    if not graphics(project):
        if s != 'compute':
            raise ValueError(
                'This shader stage needs a graphics pipeline or purpose compile; it cannot be dispatched as compute'
            )
        return
    p = project['pipeline']
    stages = {**p['stages'], s: project['source']}
    targets = color_targets(p)
    samples = p.get('samples', 1)
    extent = targets[0]['extent']
    if any(t['extent'] != extent for t in targets):
        raise ValueError('Render targets must have identical extents')
    depth = p.get('depth_stencil', {})
    if depth.get('stencil_test', False) or 'stencil_output' in depth:
        if depth.get('format') != 'd32_float_s8_uint':
            raise ValueError('Stencil requires d32_float_s8_uint')
    if samples > 1 and any(k in depth for k in ('depth_output', 'stencil_output')):
        raise ValueError('Multisampled depth/stencil readback is not implemented; omit these outputs or use samples 1')
    memory = sum(FORMATS[t['format']]['bytes'] * (samples + (samples > 1)) for t in targets)
    if depth:
        memory += samples * (8 if depth['format'] == 'd32_float_s8_uint' else 4)
    if extent[0] * extent[1] * memory > 512 * 1024**2:
        raise ValueError('Raster attachments exceed aggregate 512 MiB budget')
    for t in targets:
        blend = t.get('blend', {})
        if blend.get('enable', False) and ('float' not in t['format'] and 'norm' not in t['format']):
            raise ValueError('Integer render targets cannot enable blending')
        mask = blend.get('write_mask', 'rgba')
        if len(set(mask)) != len(mask):
            raise ValueError('Duplicate color write mask channel')
        if 'float' not in t['format'] and 'norm' not in t['format']:
            dtype = FORMATS[t['format']]['dtype']
            bits = int(dtype.lstrip('uint'))
            low = 0 if dtype.startswith('uint') else -(1 << (bits - 1))
            high = (1 << bits) - 1 if low == 0 else (1 << (bits - 1)) - 1
            if any(v != int(v) or not max(low, -16777216) <= v <= min(high, 16777216) for v in t.get('clear', [0] * 4)):
                raise ValueError('Integer clears must fit the target dtype and the exact float32 integer range')
    if s not in ('vertex', 'pixel', 'geometry', 'hull', 'domain', 'mesh', 'amplification'):
        raise ValueError('Selected source is not a raster stage')
    mesh = 'mesh' in stages
    if mesh:
        if 'pixel' not in stages:
            raise ValueError('Mesh raster experiments require mesh and pixel shaders')
        if set(stages) - {'mesh', 'amplification', 'pixel'}:
            raise ValueError('Mesh pipelines cannot mix vertex/geometry/hull/domain stages')
        if set(p['draw']) != {'mesh_groups'}:
            raise ValueError('Mesh draw requires only mesh_groups')
        if p.get('attributes') or any(r['kind'] in ('vertex', 'index') for r in project['resources']):
            raise ValueError('Mesh inputs use shader resources, not IA vertex/index buffers or attributes')
    else:
        if 'amplification' in stages:
            raise ValueError('Amplification requires a linked mesh shader')
        if 'mesh_groups' in p['draw']:
            raise ValueError('mesh_groups requires a mesh pipeline')
        if 'vertex' not in stages or 'pixel' not in stages:
            raise ValueError('Raster experiments require vertex and pixel shaders')
    if ('hull' in stages) != ('domain' in stages):
        raise ValueError('Hull/domain shaders must be supplied together')
    for name, source in stages.items():
        if stage(source) != name:
            raise ValueError('Pipeline stage/profile mismatch')
    draw = p['draw']
    patch = draw.get('topology') == 'patch_list'
    if patch != ('hull' in stages):
        raise ValueError('Tessellation requires patch_list topology and hull/domain stages')
    if not patch and 'patch_control_points' in draw:
        raise ValueError('Patch size only applies to tessellation')
    names = {r['name'] for r in project['resources']}
    output_names = [r['name'] for r in output_resources(project)]
    attachment_names = [t['name'] for t in targets] + [
        depth[k] for k in ('depth_output', 'stencil_output') if k in depth
    ]
    if len(set(output_names)) != len(output_names) or any(n in names for n in attachment_names):
        raise ValueError('Render target/output name conflicts with a resource or another output')
    if mesh:
        return
    index = [r for r in project['resources'] if r['kind'] == 'index']
    if len(index) > 1 or bool(index) != ('index_count' in draw):
        raise ValueError('Indexed draw requires exactly one index buffer and index_count')
    if not index and 'vertex_count' not in draw:
        raise ValueError('Draw requires vertex_count')
    if index and draw['index_count'] > index[0].get('count', min(c['count'] for c in project['tests'])):
        raise ValueError('Index draw exceeds index fixture count')
    bindings = {r['register']: r for r in project['resources'] if r['kind'] == 'vertex'}
    locations = set()
    semantics = set()
    rates = {}
    for a in p.get('attributes', []):
        slot = a.get('slot', 0)
        if slot not in bindings:
            raise ValueError('Vertex attribute has no vertex buffer binding')
        from .resources import stride

        if a['offset'] + FORMATS[a['format']]['bytes'] > stride(bindings[slot]):
            raise ValueError('Vertex attribute exceeds stride')
        semantic = (a['semantic'], a.get('semantic_index', 0))
        if a['location'] in locations or semantic in semantics:
            raise ValueError('Duplicate vertex location/semantic')
        locations.add(a['location'])
        semantics.add(semantic)
        rate = a.get('per_instance', False)
        if slot in rates and rates[slot] != rate:
            raise ValueError('A vertex binding must use one input rate')
        rates[slot] = rate


def compile_pipeline(backend, context, project, source_dir, output, compiled):
    if not graphics(project) and not compute_sequence(project) and not raytracing(project):
        return compiled
    selected = project['pipeline']['selected_pass'] if compute_sequence(project) else stage(project['source'])
    if raytracing(project):
        from .ray_contract import libraries

        selected, _ = libraries(project)
    config = {**project['pipeline'], 'stages': {}, 'selected_stage': selected}
    declared = (
        {v['name']: project['source'] if v['name'] == selected else v['source'] for v in project['pipeline']['passes']}
        if compute_sequence(project)
        else {**project['pipeline'].get('stages', {}), selected: project['source']}
    )
    if raytracing(project):
        from .ray_contract import libraries, layout

        _, declared = libraries(project)
        config['ray_layout'] = layout(project)
    for name, source in declared.items():
        if name == selected:
            result = compiled
        else:
            standalone = {**project, 'source': source}
            standalone.pop('pipeline', None)
            # Internal stage compilation retains the whole declared include bundle.
            source = {
                **source,
                'dependencies': list(dict.fromkeys([*source.get('dependencies', []), *source_files(project)])),
            }
            source['dependencies'] = [f for f in source['dependencies'] if f != source['file']]
            standalone['source'] = source
            result = backend.compile(context, standalone, source_dir, output.with_name('linked-' + name + '.bin'))
        config['stages'][name] = {k: v for k, v in result.items() if k not in ('project', 'pipeline')}
        config['stages'][name].update(entry=source['entry'], profile=source['profile'], stage=stage(source))
    compiled['pipeline'] = config
    compiled['compile_ms_total'] = sum(s['compile_ms'] for s in config['stages'].values())
    return compiled


def execution_pipeline(compiled, directory):
    if compute_sequence(compiled['project']) or raytracing(compiled['project']):
        return compiled['pipeline']
    p = compiled['pipeline']
    result = {**p, 'targets': [{**t, 'output': str(directory / (t['name'] + '.output.bin'))} for t in color_targets(p)]}
    result.pop('target', None)
    if 'depth_stencil' in p:
        result['depth_stencil'] = {**p['depth_stencil']}
        for key in ('depth_output', 'stencil_output'):
            if key in p['depth_stencil']:
                result['depth_stencil'][key + '_path'] = str(directory / (p['depth_stencil'][key] + '.output.bin'))
    return result


def validate_draw_inputs(project, case, resources):
    if not graphics(project) or mesh_pipeline(project):
        return
    import struct

    draw = project['pipeline']['draw']
    attributes = project['pipeline'].get('attributes', [])
    maximum = draw.get('vertex_count', 1) - 1
    for r in resources:
        if r['kind'] == 'index':
            fmt = '<H' if r['dtype'] == 'uint16' else '<I'
            values = [v[0] for v in struct.iter_unpack(fmt, Path(r['input']).read_bytes())]
            if draw['index_count'] > len(values):
                raise ValueError('Draw index count exceeds index buffer')
            maximum = max(values[: draw['index_count']])
    for r in resources:
        if r['kind'] == 'vertex':
            instance = any(a.get('slot', 0) == r['register'] and a.get('per_instance', False) for a in attributes)
            count = r.get('count', case['count'])
            required = draw.get('instance_count', 1) if instance else maximum + 1
            if required > count:
                raise ValueError('Draw references vertex/instance elements outside supplied buffers')
