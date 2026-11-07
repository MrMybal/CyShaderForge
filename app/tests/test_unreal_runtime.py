"""Independent cooked runtime readback verification; synthetic contract tests."""

import struct
import pytest
from cyshaderforge.unreal_runtime import verify, COUNTS
from cyshaderforge.project import write_json


def receipt(root):
    cases = []
    for count in COUNTS:
        file = root / f'{count}.bin'
        values = [(i * 17) ^ 0x5A5A if i < count else 0xCDCDCDCD for i in range(count + 64)]
        file.write_bytes(struct.pack('<' + 'I' * len(values), *values))
        cases.append({'count': count, 'guard_elements': 64, 'file': file.name, 'passed': True})
    result = {
        'schemaVersion': 1,
        'shader_type': 'FCysfRuntimeProbeCS',
        'real_rhi': True,
        'requires_cooked_data': True,
        'engine_version': '5.5.4-1+Test',
        'output_hash': 'a' * 40,
        'gpu': 'Synthetic',
        'driver_version': 'Test',
        'backend': 'D3D12',
        'cases': cases,
        'passed': True,
        'benchmarked': False,
    }
    write_json(root / 'runtime.json', result)
    return result


def test_runtime_cooked_oracle_and_exact_shader_identity(tmp_path):
    receipt(tmp_path)
    result = verify(tmp_path, expected_output_hash='a' * 40)
    assert result['passed'] and result['independently_verified'] and result['gain_claim'] is None
    assert all(c['sha256'] for c in result['cases'])
    with pytest.raises(ValueError, match='different shader'):
        verify(tmp_path, expected_output_hash='b' * 40)


def test_runtime_uncooked_is_an_explicit_distinct_mode(tmp_path):
    value = receipt(tmp_path)
    value['requires_cooked_data'] = False
    write_json(tmp_path / 'runtime.json', value)
    with pytest.raises(ValueError, match='not produced by a cooked'):
        verify(tmp_path)
    assert verify(tmp_path, require_cooked=False)['passed']


@pytest.mark.parametrize('count,index', [(0, 0), (65, 0), (65, 65), (4097, 4160)])
def test_runtime_false_success_and_guard_writes_are_rejected(tmp_path, count, index):
    receipt(tmp_path)
    file = tmp_path / f'{count}.bin'
    data = bytearray(file.read_bytes())
    data[index * 4] ^= 1
    file.write_bytes(data)
    with pytest.raises(ValueError, match='independent CPU oracle'):
        verify(tmp_path)


def test_runtime_duplicate_files_or_missing_cases_are_not_coverage(tmp_path):
    value = receipt(tmp_path)
    value['cases'][1]['file'] = value['cases'][0]['file']
    write_json(tmp_path / 'runtime.json', value)
    with pytest.raises(ValueError, match='ambiguous'):
        verify(tmp_path)
