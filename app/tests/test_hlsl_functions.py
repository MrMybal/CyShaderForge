"""Function discovery tests: identity, near matches and conservative context."""

from pathlib import Path
import json
import pytest

from cyshaderforge.hlsl_functions import analyze, similarity
from cyshaderforge.function_index import FunctionIndex, scan, automatic


def source(tmp_path, name, code):
    p = tmp_path / name
    p.write_text(code, encoding='utf-8')
    return p


def function(code, name='F'):
    return next(f for f in analyze(code)['functions'] if f['name'] == name)


def test_comments_strings_directives_and_prototypes_do_not_invent_functions():
    code = '''// float fake() { return 0; }
/* void fake2() { } */
#define FAKE(x) { fake3(x); }
#line 100 "virtual/input.ush"
float prototype(float x);
[numthreads(8, 1, 1)]
void Main(uint3 id : SV_DispatchThreadID) { if (id.x) { prototype(1); } }
'''
    report = analyze(code)
    assert [f['name'] for f in report['functions']] == ['Main']
    assert report['functions'][0]['line'] == 6
    assert report['functions'][0]['calls'] == {'prototype': 1}
    assert report['warnings']


@pytest.mark.parametrize('tail', ['/* never closed', '"not closed'])
def test_unclosed_lexical_regions_are_explicit_errors(tail):
    with pytest.raises(ValueError, match='Unclosed HLSL'):
        analyze('float F(){return 1;} ' + tail)


def test_exact_fingerprint_ignores_only_comments_and_whitespace():
    a = function('float F(float x){return x * 2.0;}')
    b = function('\nfloat /* note */ F ( float x ) { return x*2.0 ; }')
    assert a['exact_id'] == b['exact_id']
    for code in [
        'float F(float x){return x * 2.1;}',
        'float F(float x){return x + 2.0;}',
        'half F(half x){return x * 2.0;}',
    ]:
        c = function(code)
        assert a['exact_id'] != c['exact_id'] and a['renamed_id'] != c['renamed_id']


def test_parameter_local_and_function_renames_group_together():
    a = function('float F(float x){float v=x*x; return v;}')
    b = function('float G(float p){float result=p*p; return result;}', 'G')
    assert a['exact_id'] != b['exact_id']
    assert a['renamed_id'] == b['renamed_id']


def test_member_fields_are_not_local_variables():
    a = function('float F(C x){float a=x.red;return a;}')
    b = function('float G(C y){float b=y.green;return b;}', 'G')
    assert a['renamed_id'] != b['renamed_id']


def test_parameter_names_do_not_erase_semantic_differences():
    a = function('float F(float POSITION:POSITION){return POSITION;}')
    b = function('float G(float SV_Position:SV_Position){return SV_Position;}', 'G')
    assert a['renamed_id'] != b['renamed_id']


def test_hoisted_declaration_remains_a_near_match(tmp_path):
    body = '\n'.join(f'float a{i}=x*{i + 1}.0+a{i - 1 if i else 0};' if i else 'float a0=x*x;' for i in range(30))
    late = 'float F(float x){' + body + 'float invariant=x*.5; return a29+invariant;}'
    early = 'float F(float x){float invariant=x*.5;' + body + 'return a29+invariant;}'
    p = source(tmp_path, 'late.hlsl', late)
    q = source(tmp_path, 'early.hlsl', early)
    idx = FunctionIndex(tmp_path / 'index')
    idx.observe_files([p, q])
    groups = idx.query('F')['groups']
    assert len(groups) == 2 and all(g['similar_matches'] for g in groups)
    assert groups[0]['similar_matches'][0]['score'] > 0.9


def test_same_file_in_multiple_compiler_contexts_is_not_collapsed(tmp_path):
    p = source(tmp_path, 'a.hlsl', 'float F(){return 1;}')
    idx = FunctionIndex(tmp_path / 'index')
    r = idx.observe_files([p], file_contexts={str(p): [{'defines': {'A': 1}}, {'defines': {'A': 2}}]})
    assert r['files_scanned'] == 2
    g = idx.query('F')['groups'][0]
    assert g['occurrences'] == 2 and g['dependency_contexts'] == 2


def test_namespace_methods_attributes_semantics_and_overloads():
    report = analyze('''namespace Outer::Inner {
struct S { float V; float Read(float x) { return V*x; } };
float F(float x) {return x;}
float F(float2 x) {return x.x;}
[earlydepthstencil] float4 Main(float2 uv:TEXCOORD):SV_Target0 { return F(uv); }
}''')
    assert [f['name'] for f in report['functions']] == [
        'Outer::Inner::S::Read',
        'Outer::Inner::F',
        'Outer::Inner::F',
        'Outer::Inner::Main',
    ]
    main = report['functions'][-1]
    assert len(main['dependency_ids']) == 2


def test_namespaced_functions_keep_distinct_lookup_names(tmp_path):
    p = source(tmp_path, 'n.hlsl', 'namespace A {float F(){return 1;}} namespace B {float F(){return 1;}}')
    idx = FunctionIndex(tmp_path / 'index')
    r = idx.observe_files([p])
    assert r['unique_exact_functions'] == 2 and r['renamed_groups'][0]['variants'] == 2
    assert idx.query('B::F')['groups'][0]['name'] == 'B::F'


def test_cbuffer_registers_and_initializers_are_not_functions():
    report = analyze('''cbuffer P:register(b0) {float4 A;};
Texture2D<float4> T:register(t0); SamplerState S:register(s0);
static const float3 V[2]={float3(1,2,3),float3(4,5,6)};
float4 F(float2 uv){ return T.Sample(S,uv); }''')
    assert [f['name'] for f in report['functions']] == ['F']
    assert report['functions'][0]['calls'] == {'T.Sample': 1}


def test_transitive_helper_globals_defines_and_flags_invalidate_context():
    code = 'float G=1; float H(float x){return x*G;} float F(float x){return H(x);}'
    a = function(code)
    variants = [code.replace('x*G', 'x+G'), code.replace('G=1', 'G=2'), '#define M 1\n' + code]
    for other in variants:
        b = function(other)
        assert a['exact_id'] == b['exact_id']
        assert a['dependency_context_id'] != b['dependency_context_id']
    b = next(f for f in analyze(code, {'flags': ['-Gis']})['functions'] if f['name'] == 'F')
    assert a['dependency_context_id'] != b['dependency_context_id']


def test_recursive_dependencies_terminate_and_are_sensitive_to_changes():
    code = 'float A(float x){return x>0?B(x-1):x;} float B(float y){return A(y);}'
    a = analyze(code)['functions']
    assert all(len(f['dependency_ids']) == 1 for f in a)
    changed = analyze(code.replace('x-1', 'x-2'))['functions']
    assert a[1]['exact_id'] == changed[1]['exact_id']
    assert a[1]['dependency_context_id'] != changed[1]['dependency_context_id']


def test_unbalanced_input_reports_partial_coverage():
    r = analyze('float F(){return 1;} float G(){')
    assert len(r['functions']) == 1 and r['warnings']
    assert not r['functions'][0]['dependency_complete']


def test_function_spans_match_source_and_report_lines():
    code = '\n// note\nfloat F(float x)\n{\n return x;\n}\n'
    f = function(code)
    assert f['line'] == 3 and f['end_line'] == 6
    assert code[f['start'] : f['end']] == 'float F(float x)\n{\n return x;\n}'


def test_fifty_renamed_definitions_and_fifty_calls_are_detected(tmp_path):
    code = '\n'.join(f'float F{i}(float x{i}){{float v{i}=x{i}*x{i};return v{i};}}' for i in range(50))
    code += '\nfloat Main(float x){return ' + '+'.join('F0(x)' for _ in range(50)) + ';}'
    p = source(tmp_path, 'many.hlsl', code)
    idx = FunctionIndex(tmp_path / 'index')
    r = idx.observe_files([p])
    assert r['function_definitions'] == 51
    assert r['renamed_groups'][0]['variants'] == 50
    assert next(c for c in r['repeated_calls'] if c['callee'] == 'F0')['static_call_sites'] == 50
    found = idx.query('F0')['groups'][0]
    assert found['callers'][0]['static_call_sites'] == 50
    assert len(found['renamed_matches']) == 20  # bounded output, full group count is retained


def test_exact_occurrences_and_near_functions_keep_operators_distinct(tmp_path):
    a = source(tmp_path, 'a.hlsl', 'float F(float x){float v=x*x;return v;}')
    b = source(tmp_path, 'b.hlsl', '\nfloat F(float x){float v=x*x;return v;}')
    c = source(tmp_path, 'c.hlsl', 'float Other(float z){float r=z+z;return r;}')
    idx = FunctionIndex(tmp_path / 'index')
    r = idx.observe_files([a, b, c])
    assert len(r['exact_groups']) == 1 and r['exact_groups'][0]['occurrences'] == 2
    g = idx.query('F')['groups'][0]
    assert g['locations'][0]['line'] == 1 and g['locations'][1]['line'] == 2
    assert g['similar_matches'][0]['group']['name'] == 'Other'
    assert 0.85 < g['similar_matches'][0]['score'] < 1
    assert not g['validated']


def test_unchanged_sources_skip_parsing_and_edits_replace_stale_occurrences(tmp_path, monkeypatch):
    p = source(tmp_path, 'x.hlsl', 'float F(float x){return x*x;}')
    idx = FunctionIndex(tmp_path / 'index')
    assert idx.observe_files([p])['changed_files'] == 1
    import cyshaderforge.function_index as module

    original = module.analyze
    monkeypatch.setattr(module, 'analyze', lambda *a: (_ for _ in ()).throw(AssertionError('Reparsed cached source')))
    assert FunctionIndex(tmp_path / 'index').observe_files([p])['cached_files'] == 1
    monkeypatch.setattr(module, 'analyze', original)
    p.write_text('float New(float x){return x+x;}')
    r = idx.observe_files([p])
    assert r['changed_files'] == 1 and not idx.query('F')['groups']
    assert idx.query('New')['groups'][0]['occurrences'] == 1


def test_same_function_with_different_helpers_is_not_same_dependency_context(tmp_path):
    a = source(tmp_path, 'a.hlsl', 'float H(float x){return x;} float F(float x){return H(x);}')
    b = source(tmp_path, 'b.hlsl', 'float H(float x){return x*2;} float F(float x){return H(x);}')
    idx = FunctionIndex(tmp_path / 'index')
    idx.observe_files([a, b])
    assert idx.query('F')['groups'][0]['dependency_contexts'] == 2


def test_query_does_not_create_an_empty_catalogue_and_escapes_like(tmp_path):
    idx = FunctionIndex(tmp_path / 'missing')
    assert not idx.query()['groups'] and not idx.directory.exists()
    p = source(tmp_path, 'a.hlsl', 'float A_1(){return 1;} float AB1(){return 1;}')
    idx.observe_files([p])
    assert [g['name'] for g in idx.query('_')['groups']] == ['A_1']
    assert not idx.query('%')['groups']


def test_invalid_batch_rolls_back_occurrence_updates(tmp_path):
    p = source(tmp_path, 'a.hlsl', 'float F(){return 1;}')
    q = source(tmp_path, 'b.hlsl', '/* unclosed')
    idx = FunctionIndex(tmp_path / 'index')
    with pytest.raises(ValueError, match='Unclosed'):
        idx.observe_files([p, q])
    assert not idx.query()['groups']


def test_preflight_does_not_create_an_index_for_oversized_scan(tmp_path):
    idx = FunctionIndex(tmp_path / 'index')
    with pytest.raises(ValueError, match='1..512'):
        idx.observe_files([])
    assert not idx.directory.exists()


def test_index_capacity_is_explicit_and_does_not_create_files(tmp_path, monkeypatch):
    monkeypatch.setenv('CYSF_FUNCTION_INDEX_MAX_MIB', '64')
    idx = FunctionIndex(tmp_path / 'index')
    assert idx.maximum_bytes == 64 * 1024**2
    assert not idx.directory.exists()
    for budget in [0, True, 1024**3 + 1]:
        with pytest.raises(ValueError, match='capacity'):
            FunctionIndex(tmp_path / 'bad', maximum_bytes=budget)


def test_directory_scan_is_filtered_and_does_not_copy_input(tmp_path):
    folder = tmp_path / 'source'
    folder.mkdir()
    p = source(folder, 'a.ush', 'float F(){return 1;}')
    source(folder, 'ignored.txt', 'float Other(){return 0;}')
    idx = FunctionIndex(tmp_path / 'index')
    r = scan(idx, [folder])
    assert r['function_definitions'] == 1
    assert not list(idx.directory.rglob('*.ush')) and p.read_text() == 'float F(){return 1;}'


def test_automatic_discovery_failure_preserves_compiler_workflow(tmp_path):
    from test_runtime import Context

    p = source(tmp_path, 'bad.hlsl', '/* never closed')
    project = {'backend': 'vulkan', 'source': {'file': p.name, 'profile': 'ps_6_0'}}
    r = automatic(
        FunctionIndex(tmp_path / 'idx'),
        Context(tmp_path / 'job'),
        tmp_path / 'report.json',
        project=project,
        source_root=tmp_path,
    )
    assert not r['available'] and 'Unclosed' in r['error']
    assert not r['validated'] and json.loads((tmp_path / 'report.json').read_text()) == r


def test_cancellation_does_not_publish_half_a_source_batch(tmp_path):
    from cyshaderforge.jobs import CyToolError
    from cyshaderforge.jobs import CancellationToken

    p = source(tmp_path, 'a.hlsl', 'float F(){return 1;}')
    token = CancellationToken()
    token.cancel()
    idx = FunctionIndex(tmp_path / 'index')
    with pytest.raises(CyToolError):
        idx.observe_files([p], cancellation=token)
    assert not idx.query()['groups']
