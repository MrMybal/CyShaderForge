"""Synthetic timing evidence tests: these tests make no GPU performance claim."""

import hashlib
import json
import shutil
from pathlib import Path
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge.jobs import RuntimeLock
from cyshaderforge.history import History
from cyshaderforge.memory import TransformationMemory, definition, snapshot
from cyshaderforge.project import digest, write_json
from cyshaderforge.validation import stats, paired_result
from cyshaderforge.tool import create_runtime
from test_runtime import wait


RECIPE = {
    'key': 'reuse-load.v1',
    'title': 'Reuse one invariant buffer load',
    'strategy': 'data_reuse',
    'recipe': 'Load the invariant input once per thread, then reuse its value inside the loop.',
    'preconditions': ['Input is immutable during dispatch; preserve arithmetic order.'],
    'scope': {'mode': 'standalone', 'stage': 'compute'},
}


def experiment(root, *, fixture='one', gpu='GPU A', status='valid_improved', binary_same=False, parent_branch=False):
    """A small, explicitly synthetic history with real hashed files and fake GPU samples."""
    project = {
        'source': {'file': 'main.hlsl', 'profile': 'cs_6_0'},
        'backend': 'd3d12',
        'resources': [],
        'tests': [{'id': 'edge', 'count': 1}],
        'constraints': {'allow_precision_change': False},
        'comparison': {'absolute': 0, 'relative': 0},
        'benchmark': {'cases': ['edge'], 'warmup': 2, 'repetitions': 4, 'rounds': 2, 'min_gain': 0.03, 'max_cv': 0.1},
    }
    root = Path(root)
    (root / 'project').mkdir(parents=True)
    write_json(root / 'project/project.cysf.json', project)
    (root / 'project/input.bin').write_bytes(fixture.encode())
    source = 'uint original;\n'
    (root / 'project/main.hlsl').write_text(source, encoding='utf8')

    def make(h, parent, code, status, program):
        vid = h.add(
            parent,
            hashlib.sha256(code.encode()).hexdigest(),
            {'changes': 'Reuse invariant input', 'strategy': 'data_reuse', 'synthetic': True},
        )
        folder = h.source_dir(vid)
        folder.mkdir(parents=True)
        (folder / 'main.hlsl').write_text(code, encoding='utf8', newline='')
        artifact = folder.parent / 'shader.bin'
        artifact.write_bytes(program)
        result = {
            'compilation': {'artifact': str(artifact), 'sha256': digest(artifact), 'format': 'synthetic'},
            'validation': {'edge': {'passed': status != 'rejected_validation'}},
            'benchmarks': {},
        }
        if parent:
            fast = stats([5.0] * 4, 0.1)
            slow = stats([10.0] * 4, 0.1)
            if status == 'valid_unstable':
                fast = stats([1.0, 5.0, 12.0, 3.0], 0.1)
            if status == 'valid_intermediate':
                fast = slow
            rounds = [
                {'order': order, 'baseline': slow, 'candidate': fast}
                for order in (['baseline', 'candidate'], ['candidate', 'baseline'])
            ]
            result['benchmarks'] = {'edge': paired_result(rounds, 0.03, 0.1, binary_identical=binary_same)}
            result['binary_identical_to_reference'] = binary_same
        h.finish(vid, status, 'Synthetic unit-test observation', result)
        return vid

    with History(root) as h:
        h.set('project', project)
        h.set('environment', {'hardware': {'name': gpu, 'driver': 'test'}, 'compiler': 'test', 'backend': 'd3d12'})
        h.set('conditions', 'Synthetic samples; not real GPU timings')
        h.set('bundle_hashes', {p.name: digest(p) for p in (root / 'project').iterdir()})
        h.set('configuration_id', 'synthetic')
        h.set('origin_root', str(root.resolve()))
        baseline = make(h, None, source, 'baseline', b'original')
        h.set('baseline', baseline)
        h.set('selected', baseline)
        parent = (
            make(h, baseline, 'uint intermediate;\n', 'valid_improved', b'intermediate') if parent_branch else baseline
        )
        variant = make(h, parent, 'uint candidate;\n', status, b'original' if binary_same else b'candidate')
    return variant


def test_repeated_distinct_wins_strengthen_score_and_failures_reduce_it(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    values = []
    for i in range(3):
        root = tmp_path / f'e{i}'
        vid = experiment(root, fixture=str(i))
        result = memory.record(root, vid, RECIPE)
        values.append(result['pattern']['statistics']['score'])
    assert 0 < values[0] < values[1] < values[2] < 100
    root = tmp_path / 'bad'
    vid = experiment(root, status='rejected_validation')
    result = memory.record(root, vid, RECIPE)
    assert result['pattern']['statistics']['score'] < values[-1]
    assert result['pattern']['statistics']['failures'] == 1
    assert memory.search()['matches'][0]['statistics']['wins'] == 3


def test_identical_pair_copy_and_reimport_do_not_inflate_evidence(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    root = tmp_path / 'e'
    vid = experiment(root)
    assert memory.record(root, vid, RECIPE)['recorded']
    assert not memory.record(root, vid, RECIPE)['recorded']
    shutil.copytree(root, tmp_path / 'moved')
    assert not memory.record(tmp_path / 'moved', vid, RECIPE)['recorded']
    other = tmp_path / 'repeat'
    second = experiment(other)
    assert memory.record(other, second, RECIPE)['recorded']
    assert memory.search()['matches'][0]['statistics']['observations'] == 1
    assert memory.search()['matches'][0]['statistics']['attempts'] == 2


def test_repeated_pair_retains_contradictory_timings_without_claiming_consistency(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    root = tmp_path / 'fast'
    vid = experiment(root)
    memory.record(root, vid, RECIPE)
    root = tmp_path / 'slow'
    vid = experiment(root, status='valid_intermediate')
    result = memory.record(root, vid, RECIPE)['pattern']['statistics']
    assert result['attempts'] == 2 and result['observations'] == 1
    assert result['wins'] == 0 and result['failures'] == 1 and result['score'] == 0


@pytest.mark.parametrize(
    'status,identical,branch,outcome',
    [
        ('valid_improved', False, False, 'measured_gain'),
        ('valid_intermediate', False, False, 'no_gain'),
        ('valid_improved', True, False, 'binary_identical'),
        ('valid_unstable', False, False, 'unstable'),
        ('valid_improved', False, True, 'lineage_gain_unattributed'),
        ('timeout', False, False, 'inconclusive'),
        ('rejected_abi', False, False, 'rejected_abi'),
        ('rejected_compile', False, False, 'rejected_compile'),
    ],
)
def test_outcomes_use_raw_evidence_not_only_status(tmp_path, status, identical, branch, outcome):
    vid = experiment(tmp_path / 'e', status=status, binary_same=identical, parent_branch=branch)
    # Runtime failures, even with partially saved samples, cannot be promoted.
    row = snapshot(tmp_path / 'e', vid, RECIPE)
    assert row['outcome'] == outcome


def test_hardware_contexts_and_scope_are_not_conflated(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    for index, (gpu, status) in enumerate([('GPU A', 'valid_improved'), ('GPU B', 'valid_intermediate')]):
        root = tmp_path / str(index)
        vid = experiment(root, gpu=gpu, status=status)
        memory.record(root, vid, RECIPE)
    matches = memory.search(context={'backend': 'd3d12'})['matches']
    assert len(matches) == 1
    configs = matches[0]['configurations']
    assert len(configs) == 2
    for c in configs:
        r = memory.search(context={'configuration_id': c['context']['configuration_id']})['matches'][0]
        assert r['statistics']['observations'] == 1
        assert r['statistics']['wins'] == (c['context']['environment']['hardware']['name'] == 'GPU A')
    assert not memory.search(context={'backend': 'vulkan'})['matches']
    assert not memory.search(context={'mode': 'unreal_host'})['matches']
    assert not memory.search(strategy='shared_memory')['matches']


def test_hints_remain_reusable_after_a_software_change_with_explicit_context_labels(tmp_path):
    root = tmp_path / 'e'
    vid = experiment(root)
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid, RECIPE)
    assert memory.hints(root, 'data_reuse')['matches'][0]['context_match'] == 'exact_configuration'
    with History(root) as h:
        env = h.setting('environment')
        env['compiler'] = 'another compiler version'
        h.set('environment', env)
    assert memory.hints(root, 'data_reuse')['matches'][0]['context_match'] == 'historical_same_gpu_name'
    with History(root) as h:
        env = h.setting('environment')
        env['hardware']['name'] = 'GPU B'
        h.set('environment', env)
    hints = memory.hints(root, 'data_reuse')
    assert hints['matches'][0]['context_match'] == 'historical_other_hardware'
    assert hints['requested_context']['environment']['hardware']['name'] == 'GPU B'


def test_incomplete_measurements_never_become_a_success(tmp_path):
    root = tmp_path / 'e'
    vid = experiment(root)
    with History(root) as h:
        node = h.get(vid)
        node['result']['benchmarks']['edge']['rounds'][0]['candidate']['samples_us'] = []
        h.finish(vid, node['status'], node['reason'], node['result'])
    assert snapshot(root, vid, RECIPE)['outcome'] == 'inconclusive'


def test_dxc_failure_is_negative_evidence_not_a_runtime_inconclusive(tmp_path):
    root = tmp_path / 'e'
    vid = experiment(root, status='rejected_error')
    with History(root) as h:
        r = h.get(vid)['result']
        r['error'] = {'code': 'CompileError', 'message': 'Synthetic syntax error'}
        h.finish(vid, 'rejected_error', 'Synthetic syntax error', r)
    assert snapshot(root, vid, RECIPE)['outcome'] == 'rejected_compile'


@pytest.mark.parametrize('target', ['source', 'artifact', 'input', 'memory'])
def test_changed_evidence_is_detected(tmp_path, target):
    root = tmp_path / 'e'
    vid = experiment(root)
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid, RECIPE)
    if target == 'source':
        (root / 'variants' / vid / 'source/main.hlsl').write_text('changed', encoding='utf8')
    if target == 'artifact':
        (root / 'variants' / vid / 'shader.bin').write_bytes(b'changed')
    if target == 'input':
        (root / 'project/input.bin').write_bytes(b'changed')
    if target == 'memory':
        next((memory.root / 'evidence').glob('*.json')).write_text('{}', encoding='utf8')
    with pytest.raises(ValueError, match='changed|checksum'):
        if target == 'memory':
            memory.search()
        else:
            memory.record(root, vid, RECIPE)


def test_immutable_recipes_and_writer_lock(tmp_path):
    root = tmp_path / 'e'
    vid = experiment(root)
    memory = TransformationMemory(tmp_path / 'memory')
    memory.record(root, vid, RECIPE)
    with pytest.raises(ValueError, match='different immutable'):
        memory.check({**RECIPE, 'recipe': 'Different algorithm'})
    with pytest.raises(ValueError, match='Invalid transformation'):
        definition({**RECIPE, 'key': '../escape'})
    with pytest.raises(ValueError, match='scope'):
        snapshot(root, vid, {**RECIPE, 'scope': {'stage': 'pixel'}})
    lock = RuntimeLock(memory.root / 'memory.lock.sqlite3')
    try:
        with pytest.raises(CyToolError, match='owned'):
            memory.record(root, vid, RECIPE)
    finally:
        lock.close()
    assert not memory.record(root, vid, RECIPE)['recorded']


def test_export_is_self_contained_labelled_and_splits_group_hardware_copies(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    for index, gpu in enumerate(['GPU A', 'GPU B']):
        root = tmp_path / str(index)
        vid = experiment(root, gpu=gpu)
        memory.record(root, vid, RECIPE)
    out = memory.export(tmp_path / 'dataset')
    shutil.rmtree(tmp_path / '0')
    shutil.rmtree(tmp_path / '1')
    rows = [json.loads(l) for l in Path(out['dataset']).read_text(encoding='utf8').splitlines()]
    assert len(rows) == 2 and rows[0]['dataset_split'] == rows[1]['dataset_split']
    assert rows[0]['sources']['before'] and rows[0]['sources']['after'] and rows[0]['patch']
    assert rows[0]['outcome'] == 'measured_gain'
    assert digest(Path(out['dataset'])) == out['manifest']['sha256']
    assert memory.export(tmp_path / 'empty', outcomes=['compile_only'])['manifest']['examples'] == 0
    with pytest.raises(ValueError, match='new export'):
        memory.export(tmp_path / 'dataset')


def test_memory_is_exposed_through_cytoolscore_and_prepare(tmp_path):
    root = tmp_path / 'e'
    vid = experiment(root)
    with create_runtime(tmp_path / 'runtime', memory_dir=tmp_path / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('memory-test')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def call(operation, p):
            job = wait(runtime, actor, runtime.submit(actor, session, operation, p))
            assert job['state'] == 'Completed', job.get('error')
            return job['outputs']

        result = call('memory_record', {'experiment': str(root), 'variant': vid, 'transformation': RECIPE})
        assert result['outcome'] == 'measured_gain'
        assert call('memory_search', {})['matches'][0]['key'] == RECIPE['key']
        prepared = call('prepare', {'experiment': str(root), 'strategy': 'data_reuse'})
        assert prepared['prompt']['transformation_memory']['matches'][0]['key'] == RECIPE['key']
        assert call('memory_export', {'destination': str(tmp_path / 'dataset')})['manifest']['examples'] == 1


def test_unreal_compile_only_and_abi_rejection_are_not_performance_wins(tmp_path):
    from test_unreal import capture, Compiler
    from test_runtime import Context
    from cyshaderforge import unreal

    cap = capture(tmp_path)
    ctx = Context(tmp_path / 'job')
    root = unreal.create(ctx, cap)['experiment']
    memory = TransformationMemory(tmp_path / 'memory')
    pattern = {**RECIPE, 'scope': {'mode': 'unreal_host', 'family': 'mesh_material'}}
    result = unreal.propose(ctx, root, 'equivalent', Compiler(), 'engine', 'host')
    saved = memory.record(root, result['variant'], pattern)
    assert saved['outcome'] == 'compile_only' and saved['pattern']['statistics']['score'] == 0
    result = unreal.propose(ctx, root, 'abi error', Compiler(), 'engine', 'host')
    saved = memory.record(root, result['variant'], pattern)
    assert saved['outcome'] == 'rejected_abi' and saved['pattern']['statistics']['wins'] == 0


@pytest.mark.parametrize('timed_out', [False, True])
def test_agent_proposal_records_recipe_automatically(tmp_path, monkeypatch, timed_out):
    import sys
    from types import SimpleNamespace
    from cyshaderforge.process_worker import ProcessWorker
    from cyshaderforge import tool

    root = tmp_path / 'e'
    vid = experiment(root)

    def fake_candidate(context, experiment, backend, code, parent, metadata, *, function_index=None):
        assert function_index is not None
        assert metadata['transformation'] == definition(RECIPE)
        if timed_out:
            with History(root) as h:
                existing = h.get(vid)
                new = h.add(h.setting('baseline'), existing['source_sha256'], metadata)
                shutil.copytree(h.source_dir(vid), h.source_dir(new))
                h.finish(new, 'timeout', 'Synthetic timeout', {})
            raise CyToolError('Timeout', 'Synthetic timeout')
        return vid

    monkeypatch.setattr(tool, 'add_candidate', fake_candidate)
    monkeypatch.setattr(
        tool,
        'create_backend',
        lambda *a, **kw: SimpleNamespace(
            gpu=ProcessWorker([sys.executable, '-c', 'pass']), compiler=ProcessWorker([sys.executable, '-c', 'pass'])
        ),
    )
    with create_runtime(tmp_path / 'runtime', memory_dir=tmp_path / 'memory') as runtime:
        actor = runtime.authenticate(runtime.create_client('agent')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(
            runtime,
            actor,
            runtime.submit(
                actor,
                session,
                'propose',
                {'experiment': str(root), 'code': 'uint candidate;', 'transformation': RECIPE},
            ),
        )
        assert job['state'] == ('Failed' if timed_out else 'Completed'), job.get('error')
    statistics = TransformationMemory(tmp_path / 'memory').search()['matches'][0]['statistics']
    assert statistics['wins'] == (0 if timed_out else 1)
    if timed_out:
        assert statistics['outcomes'] == {'inconclusive': 1}
