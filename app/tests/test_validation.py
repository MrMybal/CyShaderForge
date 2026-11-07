import struct
import math
from cyshaderforge.validation import compare, stats, paired_result

RULES = {"absolute": 1e-6, "relative": 1e-5, "nonfinite": "reject"}


def floats(*v):
    return struct.pack('<' + 'f' * len(v), *v)


def test_float_rules_zero_nonfinite_and_length():
    assert compare(floats(0, 100), floats(5e-7, 100.0001), 'float32', RULES)['passed']
    assert not compare(floats(0), floats(0.1), 'float32', RULES)['passed']
    assert not compare(floats(math.nan), floats(math.nan), 'float32', RULES)['passed']
    assert compare(floats(math.nan, math.inf), floats(math.nan, math.inf), 'float32', {**RULES, 'nonfinite': 'same'})[
        'passed'
    ]
    assert not compare(floats(math.inf), floats(-math.inf), 'float32', {**RULES, 'nonfinite': 'same'})['passed']
    assert not compare(b'1234', b'12345678', 'uint32', RULES)['passed']


def test_uints_always_exact_even_with_float_tolerances():
    a = struct.pack('<II', 0, 4294967295)
    b = struct.pack('<II', 1, 4294967295)
    c = compare(a, b, 'uint32', {'absolute': 100, 'relative': 1, 'nonfinite': 'reject'})
    assert not c['passed'] and c['failed_elements'] == 1 and c['first_mismatches'][0]['index'] == 0


def test_instability_or_one_slow_round_prevents_gain_claim():
    a = stats([100] * 10, 0.1)
    b = stats([80] * 10, 0.1)
    slow = stats([110] * 10, 0.1)
    assert paired_result([{'baseline': a, 'candidate': b}] * 2, 0.03, 0.1)['improved']
    assert not paired_result([{'baseline': a, 'candidate': b}, {'baseline': a, 'candidate': slow}], 0.03, 0.1)[
        'improved'
    ]
    noisy = stats([50, 150] * 5, 0.1)
    assert paired_result([{'baseline': a, 'candidate': noisy}] * 2, 0.03, 0.1)['unstable']


def test_zero_deltas_never_fabricate_a_gain_or_divide_by_zero():
    import json
    import pytest

    zero = stats([0, 0, 0], 0.1)
    quantized = stats([0, 1, 1], 0.1)
    positive = stats([1, 1, 1], 0.1)
    assert zero['under_resolution'] and zero['unstable'] and zero['cv'] is None
    assert quantized['under_resolution'] and quantized['unstable']
    for a, b in [(zero, zero), (positive, zero), (zero, positive), (quantized, positive)]:
        result = paired_result([{'baseline': a, 'candidate': b}], 0.03, 0.1)
        assert result['unstable'] and not result['improved'] and result['speedup'] is None and not result['comparable']
        json.dumps(result, allow_nan=False)
    with pytest.raises(ValueError):
        stats([-1, 1], 0.1)


def test_identical_binaries_cannot_turn_measurement_drift_into_optimization():
    from cyshaderforge.pipeline import same_program
    import copy

    original = {
        'format': 'spv',
        'sha256': 'main',
        'artifact': 'old',
        'pipeline': {'stages': {'miss': {'sha256': 'linked', 'entry': 'Miss', 'profile': 'lib_6_3'}}},
    }
    candidate = copy.deepcopy(original)
    candidate['artifact'] = 'new'
    assert same_program(candidate, original)
    for mutation in ('main', 'linked', 'entry', 'format', 'missing'):
        other = copy.deepcopy(candidate)
        if mutation == 'main':
            other['sha256'] = 'changed'
        if mutation == 'linked':
            other['pipeline']['stages']['miss']['sha256'] = 'changed'
        if mutation == 'entry':
            other['pipeline']['stages']['miss']['entry'] = 'Different'
        if mutation == 'format':
            other['format'] = 'dxil'
        if mutation == 'missing':
            other.pop('sha256')
        assert not same_program(other, original)
    rounds = [{'baseline': stats([100] * 7, 0.1), 'candidate': stats([70] * 7, 0.1)}] * 2
    assert paired_result(rounds, 0.03, 0.1)['improved']
    duplicate = paired_result(rounds, 0.03, 0.1, binary_identical=True)
    assert duplicate['rounds'] == rounds and not duplicate['improved'] and not duplicate['comparable']
    assert duplicate['gain_fraction'] is None and duplicate['speedup'] is None


def test_rare_spike_does_not_mark_a_stable_series_unstable():
    steady = [207.0 + 0.1 * (i % 5) for i in range(50)]
    spiked = stats(steady + [927.0], 0.1)
    assert spiked['cv'] > 0.1 and spiked['robust_cv'] < 0.01 and not spiked['unstable'] and spiked['outliers'] == 1
    noisy = stats([100.0, 150.0, 60.0, 140.0, 90.0, 160.0, 70.0] * 7, 0.1)
    assert noisy['unstable']  # genuinely dispersed timings stay unstable
