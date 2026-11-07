"""Binary deduplication, target identities and content-based reuse (synthetic, no GPU claim)."""

import hashlib
import struct
from pathlib import Path
from types import SimpleNamespace

from cyshaderforge.experiment import evaluate
from cyshaderforge.history import History
from cyshaderforge.memory import TransformationMemory
from cyshaderforge.project import digest, write_json
from cyshaderforge.validation import paired_result, stats

CONTEXT = SimpleNamespace(
    cancellation=SimpleNamespace(check=lambda: None), log=lambda *a: None, progress=lambda *a, **k: None
)

QUEST = {
    'name': 'Adreno (TM) 740',
    'vendor_id': 0x5143,
    'backend': 'vulkan',
    'subgroup_size': 64,
    'numeric_features': {'float16': True},
    'driver_version': 'Driver Build: A',
}


def quest_environment(driver='A'):
    return {
        'hardware': {**QUEST, 'driver_version': 'Driver Build: ' + driver},
        'os': 'Android 14',
        'implementation_sha256': 'impl-' + driver,
        'execution_target': {'kind': 'android_adb', 'device': {'ro.product.model': 'Quest 3'}},
    }


# --- Binary deduplication -------------------------------------------------


def test_identical_and_duplicate_programs_are_not_benchmarked_again(tmp_path):
    project = {
        'backend': 'vulkan',
        'source': {'file': 'main.hlsl', 'dependencies': []},
        'resources': [{'name': 'Out', 'kind': 'uav', 'dtype': 'float32', 'register': 0}],
        'tests': [{'id': 'case', 'count': 1, 'constants': [], 'buffers': {'Out': {'generator': 'fill', 'value': 0}}}],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'constraints': {'allow_thread_group_change': False},
        'benchmark': {'cases': ['case'], 'rounds': 2, 'min_gain': 0.03, 'max_cv': 0.1},
    }
    folder = tmp_path / 'project'
    folder.mkdir()
    (folder / 'main.hlsl').write_text('// original\nvoid main(){}')
    benchmarked = []

    class Backend:
        def compile(self, context, project, source, output):
            code = (source / 'main.hlsl').read_text()
            # Comments do not reach the program; 'FAST' produces a different one.
            output.write_bytes(b'fast' if 'FAST' in code else b'original')
            return {'artifact': str(output), 'sha256': digest(output), 'format': 'synthetic'}

        def execute(self, context, compiled, case, resources, *, benchmark, directory):
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / 'out.bin'
            path.write_bytes(struct.pack('<f', 1))
            if benchmark:
                benchmarked.append(compiled['sha256'])
            fast = compiled['sha256'] == hashlib.sha256(b'fast').hexdigest()
            return {
                'outputs': {'Out': str(path)},
                'groups': [1, 1, 1],
                'threads': [1, 1, 1],
                'samples_us': [50.0] * 5 if fast else [100.0] * 5,
            }

    with History(tmp_path / 'experiment') as h:
        root = h.root
        import shutil

        shutil.copytree(folder, root / 'project')
        for key, value in {
            'project': project,
            'configuration_id': 'test',
            'environment': {},
            'conditions': 'unit test',
        }.items():
            h.set(key, value)
        baseline = evaluate(CONTEXT, h, Backend(), parent=None, candidate=None, metadata={})
        h.set('baseline', baseline)
        assert h.get(baseline)['status'] == 'baseline' and len(benchmarked) == 1

        comment = evaluate(
            CONTEXT, h, Backend(), parent=baseline, candidate='// renamed comment\nvoid main(){}', metadata={}
        )
        node = h.get(comment)
        assert node['status'] == 'valid_intermediate' and node['result']['binary_identical_to_reference']
        assert node['result']['benchmarks']['case']['skipped'] and len(benchmarked) == 1

        fast = evaluate(CONTEXT, h, Backend(), parent=baseline, candidate='// FAST\nvoid main(){}', metadata={})
        assert h.get(fast)['status'] == 'valid_improved'
        measured = len(benchmarked)
        assert measured == 1 + 2 * 2  # baseline once, then two paired rounds

        again = evaluate(CONTEXT, h, Backend(), parent=baseline, candidate='// FAST again\nvoid main(){}', metadata={})
        node = h.get(again)
        assert node['status'] == 'valid_intermediate' and node['result']['duplicate_of'] == fast
        assert len(benchmarked) == measured
        # A duplicate never moves the selection or claims a gain of its own.
        assert not node['result']['benchmarks']['case']['improved']


# --- SPIR-V executable identity --------------------------------------------


def _module(name):
    def instruction(op, *args):
        return [((len(args) + 1) << 16) | op, *args]

    text = name.encode() + b'\0'
    text += b'\0' * (-len(text) % 4)
    words = [0x07230203, 0x00010000, 0, 3, 0]
    words += instruction(17, 1)  # OpCapability Shader
    words += instruction(14, 0, 1)  # OpMemoryModel Logical GLSL450
    words += instruction(5, 1, *struct.unpack('<' + 'I' * (len(text) // 4), text))  # OpName %1
    return struct.pack('<' + 'I' * len(words), *words)


def test_spirv_debug_names_do_not_change_executable_identity():
    from cyshaderforge.spirv_metrics import inspect_bytes, compare
    from cyshaderforge.pipeline import same_executable

    a, b = inspect_bytes(_module('Total')), inspect_bytes(_module('Sum'))
    assert a['sha256'] != b['sha256'] and a['normalized_sha256'] == b['normalized_sha256']
    assert compare(a, b)['executable_identical'] and not compare(a, b)['binary_identical']
    first = {'format': 'spv', 'sha256': a['sha256'], 'spirv_metrics': a}
    second = {'format': 'spv', 'sha256': b['sha256'], 'spirv_metrics': b}
    assert same_executable(first, second)
    assert not same_executable({**first, 'format': 'dxil'}, {**second, 'format': 'dxil'})
    linked = {'pipeline': {'stages': {'vs': {'sha256': 'x', 'entry': 'VS'}}}}
    assert not same_executable({**first, **linked}, second)


# --- Targets ------------------------------------------------------------------


def test_quest_target_is_stable_across_driver_and_software_updates():
    from cyshaderforge.targets import describe, guidance

    one = describe({'mode': 'standalone', 'backend': 'vulkan', 'environment': quest_environment('A')})
    two = describe({'mode': 'standalone', 'backend': 'vulkan', 'environment': quest_environment('B')})
    assert one['id'] == two['id']
    assert (one['platform'], one['api'], one['gpu_vendor'], one['gpu_family'], one['device'], one['architecture']) == (
        'android',
        'vulkan',
        'qualcomm',
        'adreno-7xx',
        'Quest 3',
        'tile_based',
    )
    desktop = describe(
        {
            'mode': 'standalone',
            'backend': 'd3d12',
            'environment': {'os': 'Windows-10', 'hardware': {'name': 'NVIDIA GeForce RTX 3090', 'vendor_id': 0x10DE}},
        }
    )
    assert (
        desktop['id'] != one['id'] and desktop['gpu_family'] == 'nvidia-30xx' and desktop['architecture'] == 'immediate'
    )
    unreal = describe(
        {
            'mode': 'unreal_host',
            'backend': 'SF_VULKAN_ES31_ANDROID',
            'environment': {},
            'target_profile': {'rendering': {'mobile_multiview': True, 'msaa_samples': 4}},
        }
    )
    assert (unreal['platform'], unreal['api'], unreal['gpu_vendor']) == ('android', 'vulkan', 'unknown')
    notes = ' '.join(guidance({**one, 'rendering': unreal['rendering']}, 'pixel')['hypotheses'])
    assert 'Tile-based' in notes and 'multiview' in notes and 'MSAA x4' in notes and 'FP16' in notes


def test_strategies_follow_stage_and_numeric_contract():
    from cyshaderforge.strategies import applicable, unavailable

    pixel = {
        'source': {'file': 'm.hlsl', 'profile': 'ps_6_0'},
        'constraints': {'allow_precision_change': False},
        'comparison': {'absolute': 0, 'relative': 0},
    }
    names = applicable(pixel)
    assert 'texture_fetch_reduction' in names and 'uniform_specialization' in names
    assert 'shared_memory' not in names and 'precision_reduction' not in names and 'math_approximation' not in names
    relaxed = {
        **pixel,
        'constraints': {'allow_precision_change': True},
        'comparison': {'absolute': 1e-3, 'relative': 0},
    }
    assert unavailable(relaxed, 'precision_reduction') is None and unavailable(relaxed, 'math_approximation') is None


# --- Memory: same target and already optimized functions ----------------------

BEFORE = 'float Tint(float x){return x*2.0;}\nfloat Keep(float v){return v;}\n'
AFTER = 'float Tint(float x){return x+x;}\nfloat Keep(float v){return v;}\n'
RECIPE = {
    'key': 'tint-add.v1',
    'title': 'Replace a doubling multiply by an add',
    'strategy': 'redundant_math',
    'recipe': 'x*2 -> x+x',
    'scope': {'mode': 'standalone', 'stage': 'compute'},
}


def history(root, driver):
    project = {
        'source': {'file': 'main.hlsl', 'profile': 'cs_6_0'},
        'backend': 'vulkan',
        'resources': [],
        'tests': [{'id': 'edge', 'count': 1}],
        'constraints': {'allow_precision_change': False},
        'comparison': {'absolute': 0, 'relative': 0},
        'benchmark': {'cases': ['edge'], 'warmup': 2, 'repetitions': 4, 'rounds': 2, 'min_gain': 0.03, 'max_cv': 0.1},
    }
    root = Path(root)
    (root / 'project').mkdir(parents=True)
    write_json(root / 'project/project.cysf.json', project)
    (root / 'project/main.hlsl').write_text(BEFORE, encoding='utf8')

    def make(h, parent, code, status, program):
        vid = h.add(parent, hashlib.sha256(code.encode()).hexdigest(), {'strategy': 'redundant_math'})
        folder = h.source_dir(vid)
        folder.mkdir(parents=True)
        (folder / 'main.hlsl').write_text(code, encoding='utf8', newline='')
        artifact = folder.parent / 'shader.bin'
        artifact.write_bytes(program)
        result = {
            'compilation': {'artifact': str(artifact), 'sha256': digest(artifact), 'format': 'synthetic'},
            'validation': {'edge': {'passed': True}},
            'benchmarks': {},
        }
        if parent:
            rounds = [
                {'order': o, 'baseline': stats([10.0] * 4, 0.1), 'candidate': stats([5.0] * 4, 0.1)}
                for o in (['baseline', 'candidate'], ['candidate', 'baseline'])
            ]
            result['benchmarks'] = {'edge': paired_result(rounds, 0.03, 0.1)}
        h.finish(vid, status, 'synthetic', result)
        return vid

    with History(root) as h:
        h.set('project', project)
        h.set('environment', quest_environment(driver))
        h.set('conditions', 'synthetic')
        h.set('bundle_hashes', {p.name: digest(p) for p in (root / 'project').iterdir()})
        h.set('configuration_id', 'synthetic-' + driver)
        h.set('origin_root', str(root.resolve()))
        baseline = make(h, None, BEFORE, 'baseline', b'original')
        h.set('baseline', baseline)
        h.set('selected', baseline)
        return make(h, baseline, AFTER, 'valid_improved', b'candidate')


def test_memory_finds_same_target_and_already_optimized_functions(tmp_path):
    memory = TransformationMemory(tmp_path / 'memory')
    variant = history(tmp_path / 'old', 'A')
    saved = memory.record(tmp_path / 'old', variant, RECIPE)
    assert saved['outcome'] == 'measured_gain'
    evidence = memory._read(next(iter(saved['pattern']['evidence'].values())))
    assert [f['name'] for f in evidence['changed_functions']] == ['Tint']
    assert evidence['target']['device'] == 'Quest 3'

    history(tmp_path / 'new', 'B')  # same Quest after a driver/software update
    hints = memory.hints(tmp_path / 'new', 'redundant_math', BEFORE)
    assert hints['matches'] and hints['matches'][0]['context_match'] == 'same_target'
    assert hints['target']['gpu_family'] == 'adreno-7xx'
    found = hints['already_optimized_functions']
    assert found[0]['function'] == 'Tint' and found[0]['match'] == 'exact_function' and found[0]['same_target']

    renamed = 'float Shade(float y){return y*2.0;}\n'
    assert memory.related(renamed)[0]['match'] == 'renamed_function'
    assert memory.related('float Other(float x){return x;}\n') == []
    # Re-recording the same attempt must not create a second observation.
    again = memory.record(tmp_path / 'old', variant, RECIPE)
    assert not again['recorded']


def test_memory_index_is_a_disposable_cache_kept_in_sync(tmp_path):
    from cyshaderforge.memory_index import NAME

    memory = TransformationMemory(tmp_path / 'memory')
    assert memory.search()['matches'] == [] and memory.related(BEFORE) == []
    memory.record(tmp_path / 'old', history(tmp_path / 'old', 'A'), RECIPE)
    first = memory.search(strategy='redundant_math')['matches']
    assert first[0]['statistics']['wins'] == 1 and (tmp_path / 'memory' / NAME).is_file()
    # A second recorded attempt is visible immediately: memory.json changed.
    memory.record(tmp_path / 'new', history(tmp_path / 'new', 'B'), RECIPE)
    second = memory.search(strategy='redundant_math')['matches'][0]
    assert second['statistics']['attempts'] == 2 and len(second['configurations']) == 2
    # Deleting the index loses nothing; it is rebuilt from memory.json and evidence.
    for path in (tmp_path / 'memory').glob(NAME + '*'):
        path.unlink()
    rebuilt = memory.search(strategy='redundant_math')['matches'][0]
    assert rebuilt['statistics'] == second['statistics'] and rebuilt['examples'] == second['examples']
    assert memory.related(BEFORE)[0]['function'] == 'Tint'


def test_stable_power_state_is_refused_without_developer_mode(monkeypatch):
    import pytest
    from cyshaderforge import backend as module
    from cyshaderforge.vulkan_backend import VulkanBackend

    called = []
    d3d12 = object.__new__(module.D3D12Backend)
    d3d12.adapter, d3d12.debug, d3d12.dxc = 0, False, Path('dxc.exe')
    d3d12.gpu = SimpleNamespace(run=lambda *a: called.append(a))
    compiled = {
        'artifact': 'shader.bin',
        'project': {'benchmark': {'warmup': 1, 'repetitions': 3, 'stable_power_state': True}},
    }
    case = {'constants': [], 'count': 1}
    monkeypatch.setattr(module, 'developer_mode', lambda: False)
    with pytest.raises(ValueError, match='developer mode'):
        d3d12.execute(CONTEXT, compiled, case, [], benchmark=True)
    assert not called  # the worker never received a request that would remove the device
    with pytest.raises(ValueError, match='D3D12-only'):
        object.__new__(VulkanBackend).execute(CONTEXT, compiled, case, [], benchmark=True)
