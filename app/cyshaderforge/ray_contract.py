"""Portable ray libraries and shader tables; no API or engine objects."""

KINDS = {'raygeneration', 'miss', 'closesthit', 'anyhit', 'intersection', 'callable'}


def libraries(project):
    p = project['pipeline']
    selected = p.get('selected_shader', project['source'].get('stage', 'library'))
    return selected, {**p.get('shaders', p.get('stages', {})), selected: project['source']}


def layout(project):
    p = project['pipeline']
    selected, shaders = libraries(project)
    if selected in p.get('shaders', p.get('stages', {})):
        raise ValueError('Only project.source supplies the selected ray shader')
    if not p.get('shaders') and 'selected_shader' not in p:
        if any(name != s.get('stage') for name, s in shaders.items()):
            raise ValueError('Ray stage/source profile mismatch')
    if any(s.get('stage') not in KINDS or not s['profile'].startswith('lib_') for s in shaders.values()):
        raise ValueError('Ray stage/source profile mismatch')
    if any(name.startswith('CysfHitGroup') for name in shaders):
        raise ValueError('CysfHitGroup prefix is reserved for hit group IDs')
    reserved = {'CON', 'PRN', 'AUX', 'NUL', *[f'COM{i}' for i in range(1, 10)], *[f'LPT{i}' for i in range(1, 10)]}
    if any(name.upper() in reserved for name in shaders):
        raise ValueError('Shader IDs cannot use Windows reserved file names')
    entries = [s['entry'] for s in shaders.values()]
    if len(set(entries)) != len(entries) or any(e.startswith('CysfHitGroup') for e in entries):
        raise ValueError('Ray exports require distinct names; CysfHitGroup prefix is reserved')
    if 'tables' in p:
        t = p['tables']
        hit_groups = t['hit_groups']
    else:
        if not {'raygeneration', 'miss', 'closesthit'} <= shaders.keys():
            raise ValueError('Ray pipelines require raygeneration, miss and closesthit shaders')
        group = {
            'name': 'default',
            'closesthit': 'closesthit',
            **{k: k for k in ('anyhit', 'intersection') if k in shaders},
        }
        hit_groups = [group]
        t = {
            'raygeneration': {'shader': 'raygeneration'},
            'miss': [{'shader': 'miss'}],
            'hit': [{'group': 'default'}],
            'callable': [{'shader': 'callable'}] if 'callable' in shaders else [],
        }
    names = [g['name'] for g in hit_groups]
    if len(names) != len(set(names)):
        raise ValueError('Duplicate hit group name')
    used = set()

    def require(name, kind):
        if name not in shaders or shaders[name].get('stage') != kind:
            raise ValueError(f'Ray table requires a declared {kind} shader: {name}')
        used.add(name)

    for group in hit_groups:
        for kind in ('closesthit', 'anyhit', 'intersection'):
            if kind in group:
                require(group[kind], kind)
    local = p.get('local_constants')
    count = local['count'] if local else 0

    def record(r, kind):
        if len(r.get('constants', [])) != count:
            raise ValueError('Every shader record must match local_constants.count')
        if kind == 'hit':
            if r['group'] not in names:
                raise ValueError('Shader record references an undeclared hit group')
            name = 'CysfHitGroup_' + r['group']
        else:
            require(r['shader'], kind)
            name = r['shader']
        return {'shader': name, 'constants': r.get('constants', [])}

    result = {
        'raygeneration': [record(t['raygeneration'], 'raygeneration')],
        **{kind: [record(r, kind) for r in t[kind]] for kind in ('miss', 'hit', 'callable')},
        'hit_groups': [{**g, 'name': 'CysfHitGroup_' + g['name']} for g in hit_groups],
    }
    if used != set(shaders):
        raise ValueError('Every declared ray library must be referenced by a shader table/group')
    index_names = {r['indices'] for r in project['resources'] if 'indices' in r}
    if any(
        r['kind'] == 'vertex' or (r['kind'] == 'index' and r['name'] not in index_names) for r in project['resources']
    ):
        raise ValueError('Ray pipelines cannot bind IA resources')
    scenes = [r for r in project['resources'] if r.get('type') == 'acceleration_structure']
    if not scenes:
        raise ValueError('Ray pipelines require acceleration_structure resources')
    for r in scenes:
        if any(('intersection' in g) != (r.get('geometry', 'triangles') == 'aabbs') for g in hit_groups):
            raise ValueError('Hit groups and scene geometry must match: intersection requires aabbs')
        if any(i.get('sbt_offset', 0) >= len(t['hit']) for i in r['instances']):
            raise ValueError('Instance sbt_offset exceeds hit table')
    if local:
        if 'tables' not in p:
            raise ValueError('Local constants require explicit tables')
        for r in project['resources']:
            if (
                r['kind'] == 'cbv'
                and r.get('space', 0) == local['space']
                and r['register'] <= local['register'] < r['register'] + r.get('descriptor_array', {}).get('size', 1)
            ):
                raise ValueError('Local root constants overlap a global cbuffer')
        if local['register'] == 0 and local['space'] == 0:
            raise ValueError('Local constants cannot overlap global b0')
    return result


def validate_indices(resources):
    by_name = {r['name']: r for r in resources}
    for r in resources:
        if 'indices' not in r:
            continue
        index = by_name.get(r['indices'])
        if r.get('type') != 'acceleration_structure' or r.get('geometry', 'triangles') != 'triangles':
            raise ValueError('Only triangle acceleration structures accept indices')
        if (
            not index
            or index.get('type') != 'index_buffer'
            or index['kind'] != 'index'
            or index.get('dtype') not in ('uint16', 'uint32')
            or index.get('components', 1) != 1
            or not index.get('count')
            or index['count'] % 3
        ):
            raise ValueError('AS indices require a fixed-count uint16/uint32 index_buffer with triangle triples')
