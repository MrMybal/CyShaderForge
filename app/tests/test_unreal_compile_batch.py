import json
from pathlib import Path
import pytest
from cyshaderforge.project import digest, write_json
from cyshaderforge.unreal_compile_batch import load_plan, run, estimate
from test_unreal import capture
from test_runtime import Context


@pytest.mark.parametrize('ids', [['../escape'], ['A', 'a'], ['CON'], ['bad.name']])
def test_batch_rejects_ambiguous_or_escaping_ids(tmp_path, ids):
    shader = tmp_path / 'candidate.hlsl'
    shader.write_text('code')
    file = tmp_path / 'plan.json'
    write_json(
        file,
        {
            'schemaVersion': 1,
            'jobs': [{'id': name, 'capture': str(tmp_path), 'candidate': str(shader)} for name in ids],
        },
    )
    with pytest.raises(ValueError):
        load_plan(file)


def test_native_batch_snapshots_inputs_and_rejects_changed_abi(tmp_path):
    source = capture(tmp_path)
    good = tmp_path / 'good.hlsl'
    good.write_text('valid')
    bad = tmp_path / 'bad.hlsl'
    bad.write_text('abi change')
    plan = tmp_path / 'plan.json'
    write_json(
        plan,
        {
            'schemaVersion': 1,
            'jobs': [
                {'id': 'good', 'capture': str(source), 'candidate': str(good)},
                {'id': 'bad', 'capture': str(source), 'candidate': str(bad)},
            ],
        },
    )

    class Worker:
        def run(self, context, request):
            good.write_text('edited after snapshot')
            frozen = json.loads(Path(request['source']).read_text())
            assert frozen['jobs'][0]['capture'] != str(source)
            assert Path(frozen['jobs'][0]['candidate']).read_text() == 'valid'
            rows = []
            for job in frozen['jobs']:
                for role in ['original', 'candidate']:
                    folder = Path(request['destination']) / job['id'] / role
                    folder.mkdir(parents=True)
                    artifact = folder / 'shader.uebin'
                    artifact.write_bytes(role.encode())
                    write_json(
                        folder / 'compilation.json',
                        {
                            'compiled': True,
                            'candidate_sha256': digest(Path(job['candidate'])),
                            'bindings': {'slot': 2 if role == 'candidate' and job['id'] == 'bad' else 1},
                            'artifact_sha256': digest(artifact),
                        },
                    )
                rows.append({'id': job['id'], 'original_compiled': True, 'candidate_compiled': True})
            return {
                'result': {
                    'schemaVersion': 1,
                    'complete': True,
                    'jobs': rows,
                    'outputs_validated': False,
                    'benchmarked': False,
                }
            }

    context = Context(tmp_path / 'job')
    context.progress = lambda *a, **k: None
    from cyshaderforge.function_index import FunctionIndex

    result = run(
        context,
        Worker(),
        plan,
        'engine',
        'host',
        tmp_path / 'result',
        function_index=FunctionIndex(tmp_path / 'functions'),
    )
    assert (Path(result['inputs']).parent / 'good/functions.json').is_file()
    assert result['report']['jobs'][0]['binding_abi_passed']
    assert not result['report']['jobs'][1]['binding_abi_passed']
    assert not result['report']['all_compiled_and_compatible']
    assert not result['report']['outputs_validated']
    assert Path(result['inputs']).is_file()


def test_native_batch_refuses_corrupted_capture_before_compilation(tmp_path):
    root = capture(tmp_path)
    (root / 'job.bin').write_bytes(b'tampered')
    candidate = tmp_path / 'candidate.hlsl'
    candidate.write_text('valid')
    plan = tmp_path / 'plan.json'
    write_json(plan, {'schemaVersion': 1, 'jobs': [{'id': 'one', 'capture': str(root), 'candidate': str(candidate)}]})
    context = Context(tmp_path / 'job')
    context.progress = lambda *a, **k: None
    with pytest.raises(ValueError, match='hash mismatch'):
        run(context, None, plan, 'engine', 'host', tmp_path / 'result')


def test_small_native_batch_reserves_space_for_its_actual_inputs(tmp_path):
    root = capture(tmp_path)
    candidate = tmp_path / 'candidate.hlsl'
    candidate.write_text('valid')
    plan = tmp_path / 'plan.json'
    write_json(plan, {'schemaVersion': 1, 'jobs': [{'id': 'one', 'capture': str(root), 'candidate': str(candidate)}]})
    requested = estimate({'source': str(plan)})
    assert 128 * 1024**2 < requested['diskBytes'] < 129 * 1024**2
    assert requested['ramBytes'] >= 1024**3


def test_receipt_written_is_not_mistaken_for_compiler_success(tmp_path):
    root = capture(tmp_path)
    candidate = tmp_path / 'bad.hlsl'
    candidate.write_text('invalid')
    plan = tmp_path / 'plan.json'
    write_json(plan, {'schemaVersion': 1, 'jobs': [{'id': 'one', 'capture': str(root), 'candidate': str(candidate)}]})

    class Worker:
        def run(self, context, request):
            jobs = json.loads(Path(request['source']).read_text())['jobs']
            for side in ['original', 'candidate']:
                folder = Path(request['destination']) / 'one' / side
                folder.mkdir(parents=True)
                write_json(
                    folder / 'compilation.json',
                    {
                        'compiled': side == 'original',
                        'candidate_sha256': digest(Path(jobs[0]['candidate'])),
                        'bindings': {},
                    },
                )
            return {
                'result': {
                    'complete': True,
                    'jobs': [{'id': 'one', 'original_compiled': True, 'candidate_compiled': True}],
                }
            }

    context = Context(tmp_path / 'job')
    context.progress = lambda *a, **k: None
    result = run(context, Worker(), plan, 'engine', 'host', tmp_path / 'result')
    assert not result['report']['jobs'][0]['candidate_compiled']
    assert not result['report']['jobs'][0]['binding_abi_passed']
    assert not result['report']['all_compiled_and_compatible']


def test_stage_overrides_from_native_batches(tmp_path, monkeypatch):
    from cyshaderforge import unreal_compile_batch as batch
    from cyshaderforge.project import digest, write_json

    captures = {}
    jobs = []
    for i, (abi_same, identical) in enumerate([(True, False), (False, False), (True, True)]):
        capture = tmp_path / f'in/job-{i}/capture'
        capture.mkdir(parents=True)
        candidate = tmp_path / f'in/job-{i}/candidate.hlsl'
        candidate.write_text(f'candidate {i}')
        context = f'{i}' * 64
        captures[str(capture)] = {
            'context_id': context,
            'engine_version': '5.5.3',
            'files': {'source.hlsl': 'a' * 64},
            'source': 'source.hlsl',
            'selection': {'stage': 'pixel'},
            'compiler_context': {'shader_format': 'SF_VULKAN_ES31_ANDROID'},
        }
        jobs.append({'id': f'job-{i}', 'capture': str(capture), 'candidate': str(candidate)})
        for role in ('original', 'candidate'):
            write_json(
                tmp_path / f'out/job-{i}/{role}/compilation.json',
                {
                    'compiled': True,
                    'context_id': context,
                    'bindings': {'t0': 1} if (role == 'original' or abi_same) else {'t0': 2},
                    'candidate_sha256': digest(candidate) if role == 'candidate' else 'a' * 64,
                    'artifact_sha256': 'same' if identical or role == 'original' else 'new',
                    'output_hash': role,
                },
            )
    write_json(tmp_path / 'in/plan.json', {'schemaVersion': 1, 'jobs': jobs})
    monkeypatch.setattr(batch, 'load_capture', lambda root: captures[str(root)])
    result = batch.stage_overrides([(tmp_path / 'in', tmp_path / 'out')], tmp_path / 'package')
    assert result['overrides'] == 1
    assert sorted(s['reason'] for s in result['skipped']) == [
        'native program identical to the original',
        'resource binding ABI changed',
    ]
    from cyshaderforge import unreal_overrides

    manifest, _ = unreal_overrides.package(tmp_path / 'package')
    assert manifest['overrides'][0]['state'] == 'validation_only' and manifest['overrides'][0]['context_id'] == '0' * 64
