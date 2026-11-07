"""Function-first planning/fixtures and static metrics; no GPU timing claims."""

import hashlib, json, struct
from pathlib import Path
import pytest
from cyshaderforge.spirv_metrics import inspect_bytes, compare
from cyshaderforge.function_campaign import plan
from cyshaderforge.function_index import FunctionIndex
from cyshaderforge.function_fixture import prepare
from cyshaderforge.function_library import FunctionLibrary
from cyshaderforge.hlsl_functions import analyze
from cyshaderforge.history import History
from cyshaderforge.project import digest


def module(extra=b''):
    return struct.pack('<5I', 0x07230203, 0x00010600, 0, 4, 0) + struct.pack('<I', 1 << 16) + extra


def test_raw_and_native_metrics_use_framed_module_not_container_size():
    raw = module()
    native = b'UE-header!' + struct.pack('<I', len(raw)) + raw + b'trailer'
    a = inspect_bytes(raw)
    b = inspect_bytes(native, 'uncompressed_rhi_shader_code_v1')
    assert a['spirv_bytes'] == b['spirv_bytes'] == 24 and b['artifact_bytes'] > 24
    assert compare(a, b)['binary_identical'] and compare(a, b)['delta']['instruction_count'] == 0
    assert a['performance_estimate'] is None
    with pytest.raises(ValueError, match='Ambiguous'):
        inspect_bytes(native + native, 'uncompressed_rhi_shader_code_v1')


@pytest.mark.parametrize(
    'value', [b'', module()[:-1], module() + struct.pack('<I', 0), module() + struct.pack('<I', 3 << 16)]
)
def test_metrics_reject_bad_instruction_boundaries(value):
    with pytest.raises(ValueError):
        inspect_bytes(value)


def test_plan_separates_declared_functions_and_reachable_material_work(tmp_path):
    code = 'float Helper(float x){return x*x;} float Dead(float x){return x+1;} void CalcPixelMaterialInputs(){float Local0=Helper(2);float Local1=Helper(2);} void Main(){CalcPixelMaterialInputs();}'
    files = []
    for name in ['a', 'b']:
        p = tmp_path / (name + '.hlsl')
        p.write_text(code)
        files.append(str(p))
    r = plan(FunctionIndex(tmp_path / 'index'), files, roots=['Main'])
    assert r['program_count'] == 2 and r['unique_functions'] == 4
    assert r['material_reachable_unique_functions'] == 2
    assert next(g for g in r['functions'] if g['name'] == 'Dead')['entry_reachable_occurrences'] == 0
    assert next(g for g in r['functions'] if g['name'] == 'Helper')['entry_reachable_occurrences'] == 2
    assert r['programs'][0]['material_inputs']['repeated_expression_candidates'][0]['count'] == 2
    assert not r['validated'] and not r['benchmarked']


def test_numeric_fixture_preserves_bits_matrix_and_out_values(tmp_path):
    p = tmp_path / 's.hlsl'
    p.write_text('float3 F(float3x3 m,uint u,inout float2 q,out uint z){z=u;q*=2;return mul(float3(q,1),m);}')
    f = analyze(p.read_text())['functions'][0]
    result = prepare(p, f['exact_id'], tmp_path / 'fixture', rows=8, domains={'u': {'values': [4294967295, 0]}})
    assert result['recorded_result_vectors'] == 3
    project = json.loads((tmp_path / 'fixture/project.cysf.json').read_text())
    assert project['resources'][0]['count'] == 8 * 6
    assert project['resources'][1]['count'] == 8 * 3
    code = (tmp_path / 'fixture/original.hlsl').read_text()
    assert 'asuint(int4' not in code and 'CysfBits' in code and 'uint4(a3' in code
    assert project['comparison']['nonfinite'] == 'reject'
    with pytest.raises(ValueError, match='new function fixture'):
        prepare(p, f['exact_id'], tmp_path / 'fixture')


def test_opaque_resource_function_is_not_silently_made_numeric(tmp_path):
    p = tmp_path / 's.hlsl'
    p.write_text('float F(Texture2D t,float2 uv){return t.Load(int3(0,0,0)).x;}')
    f = analyze(p.read_text())['functions'][0]
    with pytest.raises(ValueError, match='explicit'):
        prepare(p, f['exact_id'], tmp_path / 'fixture')
    assert not (tmp_path / 'fixture').exists()


def synthetic_history(root, *, outside=False):
    # Explicit synthetic history, with real readback bytes and artifact hashes.
    original = 'float F(float x){return x*2;}\nfloat G(float x){return x;}'
    candidate = 'float F(float x){return x+x;}\nfloat G(float x){return x' + ('+1' if outside else '') + ';}'
    project = {
        'backend': 'vulkan',
        'source': {'file': 'main.hlsl', 'profile': 'cs_6_0'},
        'resources': [{'name': 'Out', 'kind': 'uav', 'register': 0, 'dtype': 'float32'}],
        'tests': [{'id': 'edge', 'count': 1}],
        'constraints': {},
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'benchmark': {'cases': ['edge'], 'repetitions': 5, 'rounds': 2, 'max_cv': 0.1, 'min_gain': 0.03},
    }
    (root / 'project').mkdir(parents=True)
    (root / 'project/main.hlsl').write_text(original)
    with History(root) as h:
        for key, value in {
            'project': project,
            'bundle_hashes': {'main.hlsl': digest(root / 'project/main.hlsl')},
            'environment': {'hardware': {'name': 'synthetic'}, 'compiler': 'synthetic'},
            'conditions': 'Synthetic test',
            'configuration_id': 'synthetic',
        }.items():
            h.set(key, value)
        ids = []
        for source in [original, candidate]:
            vid = h.add(
                ids[0] if ids else None,
                hashlib.sha256(source.encode()).hexdigest(),
                {'synthetic': True, 'changes': 'test'},
            )
            folder = h.source_dir(vid)
            folder.mkdir(parents=True)
            (folder / 'main.hlsl').write_text(source, newline='')
            artifact = folder.parent / 'shader.bin'
            artifact.write_bytes(source.encode())
            out = folder.parent / 'out.bin'
            out.write_bytes(struct.pack('<f', 2))
            h.finish(
                vid,
                'valid_intermediate' if ids else 'baseline',
                'Synthetic',
                {
                    'compilation': {'artifact': str(artifact), 'sha256': digest(artifact)},
                    'validation': {'edge': {'passed': True, 'outputs': {'Out': str(out)}}},
                    'benchmarks': {},
                },
            )
            ids.append(vid)
        h.set('baseline', ids[0])
        h.set('selected', ids[0])
    return ids[-1], analyze(original)['functions'][0]['exact_id']


def test_library_checks_saved_outputs_deduplicates_and_applies_only_exact_match(tmp_path):
    root = tmp_path / 'experiment'
    vid, key = synthetic_history(root)
    lib = FunctionLibrary(tmp_path / 'lib')
    args = (root, vid, key, {'input_domain': 'Synthetic finite x=1 fixture'})
    result = lib.record(*args)
    assert result['recorded'] and not lib.record(*args)['recorded']
    p = tmp_path / 'target.hlsl'
    p.write_text('// different context\nfloat F(float x) {return x * 2;}\nfloat H(){return 4;}')
    out = lib.apply(result['key'], p, tmp_path / 'candidate.hlsl')
    assert out['requires_target_validation'] and not out['validated'] and out['replacements'] == 1
    assert 'float H(){return 4;}' in (tmp_path / 'candidate.hlsl').read_text()
    with History(root, writable=False) as h:
        output = h.get(vid)['result']['validation']['edge']['outputs']['Out']
    Path(output).write_bytes(struct.pack('<f', 3))
    with pytest.raises(ValueError, match='independent revalidation'):
        lib.record(*args)


def test_library_rejects_edits_to_other_functions_and_tampered_catalog(tmp_path):
    vid, key = synthetic_history(tmp_path / 'exp', outside=True)
    lib = FunctionLibrary(tmp_path / 'lib')
    with pytest.raises(ValueError, match='outside'):
        lib.record(tmp_path / 'exp', vid, key, {'input_domain': 'x=1'})
    assert not lib.path.exists()


def test_sdk_exposes_function_first_operations_without_a_gpu(tmp_path, monkeypatch):
    from cyshaderforge.tool import create_runtime
    from test_runtime import wait

    monkeypatch.setattr(
        'cyshaderforge.tool.create_backend', lambda *a, **k: pytest.fail('Static operation probed a GPU')
    )
    p = tmp_path / 'source.hlsl'
    p.write_text('float F(float x){return x*2;}')
    key = analyze(p.read_text())['functions'][0]['exact_id']
    artifact = tmp_path / 'a.spv'
    artifact.write_bytes(module())
    vid, fid = synthetic_history(tmp_path / 'experiment')
    with create_runtime(tmp_path / 'runtime', function_index_dir=tmp_path / 'index') as runtime:
        actor = runtime.authenticate(runtime.create_client('test')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(op, args):
            job = wait(runtime, actor, runtime.submit(actor, session, op, args))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        assert call('functions_plan', {'sources': [str(p)], 'roots': ['F']})['report']['unique_functions'] == 1
        assert (
            call(
                'functions_fixture',
                {'source': str(p), 'function_id': key, 'destination': str(tmp_path / 'fixture'), 'rows': 8},
            )['report']['rows']
            == 8
        )
        assert call('spirv_inspect', {'artifact': str(artifact)})['report']['instruction_count'] == 1
        entry = call(
            'functions_record',
            {
                'experiment': str(tmp_path / 'experiment'),
                'variant': vid,
                'function_id': fid,
                'contract': {'input_domain': 'Synthetic x=1'},
            },
        )
        assert call('functions_library', {})['count'] == 1
        assert call(
            'functions_apply', {'key': entry['key'], 'source': str(p), 'destination': str(tmp_path / 'candidate.hlsl')}
        )['requires_target_validation']


def test_generated_matrix_out_fixture_compiles_with_available_dxc(tmp_path):
    import subprocess
    from cyshaderforge.project import ROOT

    compiler = ROOT / 'runtime/dxc-spirv-1.9.2609/bin/x64/dxc.exe'
    if not compiler.is_file():
        pytest.skip('Optional local DXC compiler unavailable')
    p = tmp_path / 's.hlsl'
    p.write_text('float3 F(float3x3 m,uint u,inout float2 q,out uint z){z=u;q*=2;return mul(float3(q,1),m);}')
    key = analyze(p.read_text())['functions'][0]['exact_id']
    prepare(p, key, tmp_path / 'fixture', rows=8)
    result = subprocess.run(
        [
            str(compiler),
            str(tmp_path / 'fixture/original.hlsl'),
            '-T',
            'cs_6_0',
            '-E',
            'CysfMain',
            '-spirv',
            '-fspv-target-env=vulkan1.2',
            '-Fo',
            str(tmp_path / 'out.spv'),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
