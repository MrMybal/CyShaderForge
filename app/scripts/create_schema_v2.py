"""Generate the additive v2 contract while keeping the published v1 strict."""

import copy
import json
from pathlib import Path
from cyshaderforge.resources import SCALARS, FORMATS

root = Path(__file__).resolve().parents[1] / 'cyshaderforge/schemas'
s = json.loads((root / 'project.schema.json').read_text())
s['$id'] = 'https://cyshaderforge.local/schemas/project-v2.json'
s['title'] = 'CyShaderForge portable resource project v2'
s['properties']['schemaVersion'] = {'const': 2}
integer = lambda minimum, maximum: {'type': 'integer', 'minimum': minimum, 'maximum': maximum}
field = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['name', 'dtype', 'offset'],
    'properties': {
        'name': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
        'dtype': {'enum': list(SCALARS)},
        'components': integer(1, 4),
        'offset': integer(0, 2047),
    },
}
r = s['properties']['resources']
r['maxItems'] = 64
r['items'] = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['name', 'kind', 'register', 'type'],
    'properties': {
        'name': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
        'kind': {'enum': ['srv', 'uav', 'cbv', 'sampler']},
        'register': integer(0, 31),
        'space': integer(0, 7),
        'type': {
            'enum': [
                'structured_buffer',
                'byte_address_buffer',
                'typed_buffer',
                'constant_buffer',
                'texture',
                'sampler',
            ]
        },
        'dtype': {'enum': list(SCALARS) + ['struct']},
        'components': integer(1, 4),
        'count': integer(1, 16777216),
        'stride': integer(4, 2048),
        'fields': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': field},
        'byte_size': integer(16, 65536),
        'format': {'enum': list(FORMATS)},
        'dimension': {'enum': ['1d', '2d', '3d', 'cube']},
        'extent': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': integer(1, 16384)},
        'layers': integer(1, 2048),
        'mip_levels': integer(1, 15),
        'filter': {'enum': ['point', 'linear']},
        'address': {'enum': ['clamp', 'repeat', 'mirror']},
        'min_lod': {'type': 'number', 'minimum': 0, 'maximum': 16},
        'max_lod': {'type': 'number', 'minimum': 0, 'maximum': 16},
    },
}
r['items']['allOf'] = [
    {'if': {'properties': {'type': {'const': 'texture'}}}, 'then': {'required': ['format', 'dimension', 'extent']}},
    {'if': {'properties': {'type': {'const': 'constant_buffer'}}}, 'then': {'required': ['byte_size']}},
    {
        'if': {'properties': {'dtype': {'const': 'struct'}}, 'required': ['dtype']},
        'then': {'required': ['stride', 'fields']},
    },
    {'if': {'properties': {'type': {'const': 'structured_buffer'}}}, 'then': {'required': ['dtype']}},
]
r['minItems'] = 0
r['items']['properties']['kind']['enum'] += ['vertex', 'index']
r['items']['properties']['type']['enum'] += ['vertex_buffer', 'index_buffer']
r['items']['properties']['descriptor_array'] = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['size', 'index'],
    'properties': {'size': integer(2, 32), 'index': integer(0, 31)},
}
r['items']['properties']['type']['enum'].append('acceleration_structure')
r['items']['properties']['instances'] = {
    'type': 'array',
    'minItems': 1,
    'maxItems': 1024,
    'items': {
        'type': 'object',
        'additionalProperties': False,
        'required': ['transform'],
        'properties': {
            'transform': {
                'type': 'array',
                'minItems': 12,
                'maxItems': 12,
                'items': {'type': 'number', 'minimum': -1e6, 'maximum': 1e6},
            },
            'id': integer(0, 16777215),
            'mask': integer(0, 255),
        },
    },
}
r['items']['allOf'].append(
    {
        'if': {'properties': {'type': {'const': 'acceleration_structure'}}},
        'then': {
            'required': ['dtype', 'components', 'count', 'instances'],
            'properties': {'count': integer(2, 3145728)},
        },
    }
)
s['properties']['source']['properties']['profile']['pattern'] = '^(cs|vs|ps|gs|hs|ds|ms|as|lib)_6_[0-8]$'
s['properties']['purpose'] = {'enum': ['experiment', 'compile']}
s['properties']['source']['properties']['stage'] = {
    'enum': ['raygeneration', 'miss', 'closesthit', 'anyhit', 'intersection', 'callable']
}
source = copy.deepcopy(s['properties']['source'])
target = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['name', 'format', 'extent'],
    'properties': {
        'name': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
        'format': {'enum': list(FORMATS)},
        'extent': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': integer(1, 16384)},
    },
}
compare = {'enum': ['never', 'less', 'equal', 'less_equal', 'greater', 'not_equal', 'greater_equal', 'always']}
factor = {
    'enum': [
        'zero',
        'one',
        'src_color',
        'one_minus_src_color',
        'dst_color',
        'one_minus_dst_color',
        'src_alpha',
        'one_minus_src_alpha',
        'dst_alpha',
        'one_minus_dst_alpha',
        'constant',
        'one_minus_constant',
        'src_alpha_saturate',
    ]
}
operation = {'enum': ['add', 'subtract', 'reverse_subtract', 'min', 'max']}
alpha_factor = {
    'enum': [
        f
        for f in factor['enum']
        if f not in ('src_color', 'one_minus_src_color', 'dst_color', 'one_minus_dst_color', 'src_alpha_saturate')
    ]
}
target['properties']['clear'] = {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'number'}}
target['properties']['blend'] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'enable': {'type': 'boolean'},
        'src_color': factor,
        'dst_color': factor,
        'color_op': operation,
        'src_alpha': alpha_factor,
        'dst_alpha': alpha_factor,
        'alpha_op': operation,
        'write_mask': {'type': 'string', 'pattern': '^[rgba]{0,4}$'},
    },
}
stencil_op = {
    'enum': [
        'keep',
        'zero',
        'replace',
        'increment_clamp',
        'decrement_clamp',
        'invert',
        'increment_wrap',
        'decrement_wrap',
    ]
}
face = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {'compare': compare, 'fail': stencil_op, 'depth_fail': stencil_op, 'pass': stencil_op},
}
depth = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['format'],
    'properties': {
        'format': {'enum': ['d32_float', 'd32_float_s8_uint']},
        'depth_test': {'type': 'boolean'},
        'depth_write': {'type': 'boolean'},
        'depth_compare': compare,
        'clear_depth': {'type': 'number', 'minimum': 0, 'maximum': 1},
        'clear_stencil': integer(0, 255),
        'stencil_test': {'type': 'boolean'},
        'stencil_read_mask': integer(0, 255),
        'stencil_write_mask': integer(0, 255),
        'stencil_reference': integer(0, 255),
        'front': face,
        'back': face,
        'depth_output': copy.deepcopy(target['properties']['name']),
        'stencil_output': copy.deepcopy(target['properties']['name']),
    },
}
draw = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'vertex_count': integer(1, 16777216),
        'index_count': integer(1, 16777216),
        'instance_count': integer(1, 16777216),
        'topology': {'enum': ['triangle_list', 'point_list', 'line_list', 'patch_list']},
        'patch_control_points': integer(1, 32),
        'mesh_groups': {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': integer(0, 4294967295)},
    },
}
attribute = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['semantic', 'location', 'format', 'offset'],
    'properties': {
        'semantic': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
        'semantic_index': integer(0, 31),
        'location': integer(0, 31),
        'slot': integer(0, 15),
        'offset': integer(0, 2047),
        'format': {'enum': list(FORMATS)},
        'per_instance': {'type': 'boolean'},
    },
}
s['properties']['pipeline'] = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['type', 'stages', 'draw'],
    'oneOf': [
        {'required': ['target'], 'not': {'required': ['targets']}},
        {'required': ['targets'], 'not': {'required': ['target']}},
    ],
    'properties': {
        'type': {'const': 'graphics'},
        'stages': {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                k: source for k in ['vertex', 'pixel', 'geometry', 'hull', 'domain', 'mesh', 'amplification']
            },
        },
        'target': target,
        'targets': {'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': target},
        'samples': {'enum': [1, 2, 4, 8]},
        'alpha_to_coverage': {'type': 'boolean'},
        'blend_constants': {
            'type': 'array',
            'minItems': 4,
            'maxItems': 4,
            'items': {'type': 'number', 'minimum': 0, 'maximum': 1},
        },
        'depth_stencil': depth,
        'draw': draw,
        'attributes': {'type': 'array', 'maxItems': 32, 'items': attribute},
    },
}
s['properties']['tests']['minItems'] = 0
s['properties']['benchmark']['properties']['cases']['minItems'] = 0
dispatch = {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': integer(1, 16777216)}
compute_sequence = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['type', 'selected_pass', 'passes'],
    'properties': {
        'type': {'const': 'compute_sequence'},
        'selected_pass': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
        'passes': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 16,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['name'],
                'properties': {
                    'name': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]*$'},
                    'source': source,
                    'groups': dispatch,
                    'elements': dispatch,
                },
            },
        },
    },
}
ray = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['type', 'stages', 'payload_bytes', 'attribute_bytes', 'max_recursion'],
    'properties': {
        'type': {'const': 'raytracing'},
        'stages': {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                k: source for k in ['raygeneration', 'miss', 'closesthit', 'anyhit', 'intersection', 'callable']
            },
        },
        'payload_bytes': integer(4, 4096),
        'attribute_bytes': integer(4, 32),
        'max_recursion': integer(1, 8),
    },
}
identifier = {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,63}$'}
record = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['shader'],
    'properties': {
        'shader': identifier,
        'constants': {'type': 'array', 'maxItems': 32, 'items': integer(0, 4294967295)},
    },
}
hit_record = copy.deepcopy(record)
hit_record['required'] = ['group']
hit_record['properties']['group'] = hit_record['properties'].pop('shader')
hit_group = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['name', 'closesthit'],
    'properties': {k: identifier for k in ['name', 'closesthit', 'anyhit', 'intersection']},
}
ray['required'] = ['type', 'payload_bytes', 'attribute_bytes', 'max_recursion']
ray['properties'].update(
    selected_shader=identifier,
    shaders={'type': 'object', 'maxProperties': 31, 'propertyNames': identifier, 'additionalProperties': source},
    local_constants={
        'type': 'object',
        'additionalProperties': False,
        'required': ['register', 'space', 'count'],
        'properties': {'register': integer(0, 31), 'space': integer(0, 7), 'count': integer(1, 32)},
    },
    tables={
        'type': 'object',
        'additionalProperties': False,
        'required': ['raygeneration', 'miss', 'hit_groups', 'hit', 'callable'],
        'properties': {
            'raygeneration': record,
            'miss': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': record},
            'callable': {'type': 'array', 'maxItems': 32, 'items': record},
            'hit': {'type': 'array', 'minItems': 1, 'maxItems': 64, 'items': hit_record},
            'hit_groups': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': hit_group},
        },
    },
)
ray['oneOf'] = [
    {
        'required': ['stages'],
        'not': {'anyOf': [{'required': [k]} for k in ['shaders', 'selected_shader', 'tables', 'local_constants']]},
    },
    {'required': ['shaders', 'selected_shader', 'tables'], 'not': {'required': ['stages']}},
]
r['items']['properties']['indices'] = identifier
r['items']['properties']['instances']['items']['properties']['sbt_offset'] = integer(0, 16777215)
s['properties']['pipeline'] = {'oneOf': [s['properties']['pipeline'], compute_sequence, ray]}
r['items']['properties']['geometry'] = {'enum': ['triangles', 'aabbs']}
r['items']['properties']['opaque'] = {'type': 'boolean'}
fixture = s['$defs']['fixture']
fixture['properties']['values']['items'] = {}
fixture['properties']['value'] = {}
(root / 'project-v2.schema.json').write_text(json.dumps(s, indent=2) + '\n', encoding='utf8')
