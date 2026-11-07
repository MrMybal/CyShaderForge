"""Numeric constraints inspect HLSL code while literal project token rules stay exact."""

import pytest
from cyshaderforge.project import check_source


def project():
    return {
        'source': {'file': 'main.hlsl', 'dependencies': []},
        'constraints': {'allow_precision_change': False, 'allow_approximation': False},
    }


def test_comments_and_quoted_metadata_do_not_change_precision(tmp_path):
    (tmp_path / 'main.hlsl').write_text('''// double-vision, half-resolution; rsqrt(x) in documentation
/* min16float, float16_t, mad(a,b,c), rcp(x) */
#pragma message("double and rsqrt(x) in a quoted message // /* are data")
float4 main() { return 1; }
''')
    check_source(project(), tmp_path)


@pytest.mark.parametrize(
    'expression',
    ['half x;', 'min16float x;', 'double x;', 'float x=rsqrt/**/(1.);', 'float x=rcp(1.);', 'float x=mad(1.,2.,3.);'],
)
def test_real_types_and_intrinsics_are_still_rejected(tmp_path, expression):
    (tmp_path / 'main.hlsl').write_text('// harmless comment\n' + expression)
    with pytest.raises(ValueError):
        check_source(project(), tmp_path)


def test_explicit_forbidden_source_tokens_still_include_comments(tmp_path):
    (tmp_path / 'main.hlsl').write_text('// required_marker forbidden_marker\nfloat4 main(){return 1;}')
    value = project()
    value['constraints'].update(required_tokens=['required_marker'], forbidden_tokens=['forbidden_marker'])
    with pytest.raises(ValueError, match='Forbidden token'):
        check_source(value, tmp_path)


@pytest.mark.parametrize(
    'expression,passed',
    [
        ('float x=rsqrt(max(dot(v,v),1e-8));', True),
        ('float x=rsqrt /* original */ ( max(dot(v, v), 1e-8) );', True),
        ('float x=rsqrt(max(dot(v,v),1e-6));', False),
        ('float x=rsqrt(max(dot(v,v),1e-8))+rsqrt(max(dot(v,v),1e-8));', False),
        ('float x=rcp(1.);', False),
    ],
)
def test_preserved_intrinsics_keep_exact_arguments_and_multiplicity(tmp_path, expression, passed):
    (tmp_path / 'main.hlsl').write_text(expression)
    value = project()
    value['constraints']['preserved_intrinsic_calls'] = ['rsqrt(max(dot(v,v),1e-8))']
    if passed:
        check_source(value, tmp_path)
    else:
        with pytest.raises(ValueError, match='Approximate intrinsics'):
            check_source(value, tmp_path)


def test_preserved_calls_cannot_contain_extra_code(tmp_path):
    (tmp_path / 'main.hlsl').write_text('float4 main(){return 1;}')
    value = project()
    value['constraints']['preserved_intrinsic_calls'] = ['rsqrt(x); float y=1;']
    with pytest.raises(ValueError, match='one complete'):
        check_source(value, tmp_path)


def test_nested_preserved_calls_do_not_grant_extra_occurrences(tmp_path):
    value = project()
    value['constraints']['preserved_intrinsic_calls'] = ['rsqrt(rcp(x))', 'rcp(x)']
    path = tmp_path / 'main.hlsl'
    path.write_text('float y=rsqrt(rcp(x));')
    check_source(value, tmp_path)
    path.write_text('float y=rsqrt(rcp(x))+rcp(x);')
    with pytest.raises(ValueError, match='Approximate intrinsics'):
        check_source(value, tmp_path)


@pytest.mark.parametrize('code', ['min16float4 color;', 'half2x2 transform;', 'double4 position;'])
def test_vector_and_matrix_precision_types_are_checked(tmp_path, code):
    (tmp_path / 'main.hlsl').write_text(code)
    with pytest.raises(ValueError, match='Precision-changing'):
        check_source(project(), tmp_path)


def test_preserved_precision_retains_type_name_and_constructor_arguments(tmp_path):
    value = project()
    value['constraints']['preserved_precision_uses'] = ['min16float4 color', 'min16float4(1,2,3,4)', '(min16float3)']
    path = tmp_path / 'main.hlsl'
    path.write_text('min16float4 color=min16float4(1,2,3,4); float3 x=(min16float3)color.xyz;')
    check_source(value, tmp_path)
    for code in [
        'min16float4 other;',
        'min16float3 color;',
        'float4 color=min16float4(1,2,3,5);',
        'min16float4 color; min16float4 color;',
    ]:
        path.write_text(code)
        with pytest.raises(ValueError, match='Precision-changing'):
            check_source(value, tmp_path)


def test_preserved_precision_cannot_smuggle_statements(tmp_path):
    (tmp_path / 'main.hlsl').write_text('float x;')
    value = project()
    value['constraints']['preserved_precision_uses'] = ['half x; float y;']
    with pytest.raises(ValueError, match='one original'):
        check_source(value, tmp_path)
