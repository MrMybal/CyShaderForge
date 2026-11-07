"""Numerical comparison and conservative descriptive benchmark statistics."""

import math
import struct
import statistics
import numpy as np
from .project import TYPES
from .resources import fields, stride, category


def compare(reference: bytes, candidate: bytes, dtype: str, rules: dict) -> dict:
    """Element-wise comparison, vectorized so full-resolution readbacks stay fast.

    Integers are exact. Floats pass when |a-b| <= absolute + relative*|a|;
    nonfinite values pass only under nonfinite='same' with identical classes.
    """
    scalar_bytes = struct.calcsize(TYPES[dtype])
    if len(reference) != len(candidate) or len(reference) % scalar_bytes:
        return {
            "passed": False,
            "reason": "byte_length",
            "reference_bytes": len(reference),
            "candidate_bytes": len(candidate),
        }
    native = np.dtype("<" + TYPES[dtype])
    a = np.frombuffer(reference, dtype=native)
    b = np.frombuffer(candidate, dtype=native)
    if not dtype.startswith('float'):
        bad = np.flatnonzero(a != b)
        # Python integers avoid uint64/int64 wrap-around in the reported deltas.
        deltas = [(abs(int(a[i]) - int(b[i])), max(abs(int(a[i])), 1)) for i in bad]
        max_abs = max((d for d, _ in deltas), default=0.0)
        max_rel = max((d / s for d, s in deltas), default=0.0)
    else:
        x = a.astype(np.float64)
        y = b.astype(np.float64)
        finite = np.isfinite(x) & np.isfinite(y)
        with np.errstate(invalid='ignore', over='ignore', divide='ignore'):
            absolute = np.where(finite, np.abs(x - y), 0.0)
            ok_finite = absolute <= rules["absolute"] + rules["relative"] * np.abs(x)
            relative = np.where(
                x != 0, absolute / np.where(x != 0, np.abs(x), 1.0), np.where(absolute == 0, 0.0, np.inf)
            )
        if rules["nonfinite"] == "same":
            ok_nonfinite = (np.isnan(x) & np.isnan(y)) | (x == y)
        else:
            ok_nonfinite = np.zeros(x.shape, dtype=bool)
        ok = np.where(finite, ok_finite, ok_nonfinite)
        nonfinite_bad = ~finite & ~ok_nonfinite
        absolute = np.where(nonfinite_bad, np.inf, np.where(finite, absolute, 0.0))
        relative = np.where(nonfinite_bad, np.inf, np.where(finite, relative, 0.0))
        bad = np.flatnonzero(~ok)
        max_abs = float(absolute.max()) if absolute.size else 0.0
        max_rel = float(relative.max()) if relative.size else 0.0
    first = [{"index": int(i), "reference": repr(a[i].item()), "actual": repr(b[i].item())} for i in bad[:8]]

    def finite_value(value):
        return value if math.isfinite(value) else str(value)

    return {
        "passed": bad.size == 0,
        "elements": len(reference) // scalar_bytes,
        "failed_elements": int(bad.size),
        "max_absolute": finite_value(max_abs),
        "max_relative": finite_value(max_rel),
        "first_mismatches": first,
    }


def compare_resource(reference, candidate, resource, rules):
    layout = fields(resource)
    if resource.get('dtype') != 'struct':
        return compare(reference, candidate, layout[0]['dtype'], rules)
    size = stride(resource)
    if len(reference) != len(candidate) or len(reference) % size:
        return {'passed': False, 'reason': 'byte_length'}
    checks = {}
    for field in layout:
        offset = field['offset']
        length = struct.calcsize(TYPES[field['dtype']]) * field.get('components', 1)
        extract = lambda data: (
            np.frombuffer(data, dtype=np.uint8).reshape(-1, size)[:, offset : offset + length].tobytes()
        )
        checks[field['name']] = compare(extract(reference), extract(candidate), field['dtype'], rules)
    return {
        'passed': all(v['passed'] for v in checks.values()),
        'records': len(reference) // size,
        'fields': checks,
        'padding': 'ignored; field offsets/types are compared',
    }


def stats(samples: list[float], max_cv: float) -> dict:
    if not samples or any(not math.isfinite(v) or v < 0 for v in samples):
        raise ValueError("Invalid GPU timestamps")
    mean = statistics.mean(samples)
    stdev = statistics.stdev(samples) if len(samples) > 1 else 0
    ordered = sorted(samples)
    under_resolution = any(v == 0 for v in samples)
    cv = stdev / mean if mean else None
    # Stability is judged on the median and the MAD, like the gain itself. A rare
    # preemption spike (e.g. the Quest compositor taking the GPU for one sample)
    # inflates the mean-based CV without changing the typical execution time;
    # frequent spikes still widen the MAD and mark the series unstable.
    median = statistics.median(samples)
    mad = statistics.median([abs(v - median) for v in samples])
    robust_cv = 1.4826 * mad / median if median else None
    outliers = sum(1 for v in samples if median and abs(v - median) > 3 * 1.4826 * mad + 1e-12)
    return {
        "n": len(samples),
        "median_us": statistics.median(samples),
        "mean_us": mean,
        "min_us": min(samples),
        "max_us": max(samples),
        "p95_us": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "stdev_us": stdev,
        "cv": cv,
        "robust_cv": robust_cv,
        "outliers": outliers,
        "unstable": under_resolution or robust_cv is None or robust_cv > max_cv,
        "dispersion": "robust_cv = 1.4826*MAD/median; cv is the mean-based coefficient, kept for reference",
        "under_resolution": under_resolution,
        "samples_us": samples,
    }


def paired_result(rounds: list[dict], minimum_gain: float, max_cv: float, *, binary_identical=False) -> dict:
    if binary_identical:
        measured = paired_result(rounds, minimum_gain, max_cv)
        return {
            **measured,
            'speedup': None,
            'gain_fraction': None,
            'improved': False,
            'comparable': False,
            'binary_identical': True,
            'criterion': 'identical compiled program; raw timing differences cannot establish an optimization gain',
        }
    if any(
        r[k].get('under_resolution', False) or r[k]['median_us'] <= 0 for r in rounds for k in ('baseline', 'candidate')
    ):
        return {
            'rounds': rounds,
            'speedup': None,
            'gain_fraction': None,
            'paired_ratio_cv': None,
            'unstable': True,
            'improved': False,
            'comparable': False,
            'criterion': 'zero GPU timestamp deltas are below measurable resolution; no speedup can be concluded',
        }
    ratios = [r["baseline"]["median_us"] / r["candidate"]["median_us"] for r in rounds]
    unstable = any(r[k]["unstable"] for r in rounds for k in ("baseline", "candidate"))
    ratio_cv = statistics.stdev(ratios) / statistics.mean(ratios) if len(ratios) > 1 else 0
    unstable = unstable or ratio_cv > max_cv
    gain = 1 - 1 / statistics.median(ratios)
    # Each paired round must pass, preventing a lone fast run from being advertised.
    improved = not unstable and all(1 - 1 / r >= minimum_gain for r in ratios)
    return {
        "rounds": rounds,
        "speedup": statistics.median(ratios),
        "gain_fraction": gain,
        "paired_ratio_cv": ratio_cv,
        "unstable": unstable,
        "improved": improved,
        "criterion": "every alternating paired round exceeds min_gain; all CVs below max_cv",
    }
