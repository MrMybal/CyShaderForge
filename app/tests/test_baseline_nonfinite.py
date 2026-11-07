"""Reject invalid reference data even outside the selected benchmark cases."""

from types import SimpleNamespace
import struct
import pytest
from cyshaderforge.experiment import evaluate
from cyshaderforge.history import History
from cyshaderforge.project import digest


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])
@pytest.mark.parametrize('with_index', [False, True])
def test_nonfinite_in_unbenchmarked_case_cannot_become_reference(tmp_path, value, with_index):
    project = {
        'backend': 'vulkan',
        'source': {'file': 'main.hlsl', 'dependencies': []},
        'resources': [{'name': 'Out', 'kind': 'uav', 'dtype': 'float32', 'register': 0}],
        'tests': [
            {'id': name, 'count': 1, 'constants': [], 'buffers': {'Out': {'generator': 'fill', 'value': 0}}}
            for name in ['timed', 'edge']
        ],
        'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
        'benchmark': {'cases': ['timed']},
    }
    folder = tmp_path / 'project'
    folder.mkdir()
    (folder / 'main.hlsl').write_text('void main(){}')
    context = SimpleNamespace(
        cancellation=SimpleNamespace(check=lambda: None), log=lambda *a: None, progress=lambda *a, **k: None
    )

    class Backend:
        def compile(self, context, project, source, output):
            output.write_bytes(b'compiled')
            return {'artifact': str(output), 'sha256': digest(output)}

        def execute(self, context, compiled, case, resources, *, benchmark, directory):
            assert not benchmark, 'Invalid baseline reached benchmarking'
            path = directory / 'out.bin'
            path.write_bytes(struct.pack('<f', value if case['id'] == 'edge' else 1))
            return {'outputs': {'Out': str(path)}, 'groups': [1, 1, 1], 'threads': [1, 1, 1]}

    with History(tmp_path) as history:
        for key, setting in {
            'project': project,
            'configuration_id': 'test',
            'environment': {},
            'conditions': 'unit test',
        }.items():
            history.set(key, setting)
        from cyshaderforge.function_index import FunctionIndex

        variant = evaluate(
            context,
            history,
            Backend(),
            parent=None,
            candidate=None,
            metadata={},
            function_index=FunctionIndex(tmp_path / 'function-index') if with_index else None,
        )
        result = history.get(variant)
        assert result['status'] == 'rejected_validation'
        assert result['result']['validation']['timed']['passed']
        assert not result['result']['validation']['edge']['passed']
        assert not result['result']['benchmarks']
        if with_index:
            assert result['result']['function_analysis']['available']
