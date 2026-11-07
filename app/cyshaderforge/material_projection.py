"""Prepare a bounded projection (emissive/opacity or surface attributes) of a Material replay bundle."""

from __future__ import annotations

import copy
import hashlib
import re
import shutil
from pathlib import Path

from .pipeline import source_files
from .project import confined, load_project, write_json


# Frame expression per projection. 'surface' keeps BaseColor, Normal, Roughness and
# Metallic live, so changes to those layers are compiled and timed, not optimized out.
PROJECTIONS = {
    'emissive': ' return float4(M.EmissiveColor,M.Opacity);',
    'surface': ' return float4(M.BaseColor+M.Normal*0.5,M.Roughness+M.Metallic*0.5);',
}


def _project_source(code: str, width: int, height: int, projection: str = 'emissive') -> str:
    if projection not in PROJECTIONS:
        raise ValueError('Projection attributes must be one of: ' + ', '.join(PROJECTIONS))
    declaration = 'RWStructuredBuffer<float4> CysfOutputs : register(u0,space1);'
    if code.count(declaration) != 1 or code.count('float4 CysfMain(') != 1:
        raise ValueError('Expected the generated single-Material attribute replay wrapper')
    if len(re.findall(r'\bCysfOutputs\b', code)) != 11:
        raise ValueError('Unrecognized attribute writeback; additional output uses are not supported')
    main = code.index('float4 CysfMain(')
    tail = code[main:]
    stores = re.search(r' uint id=\([^\n]+\)\*10;\r?\n((?: CysfOutputs\[id\+\d\]=[^\n]+;\r?\n){10})', tail)
    if stores is None or [int(v) for v in re.findall(r'CysfOutputs\[id\+(\d)\]', stores[1])] != list(range(10)):
        raise ValueError('Unrecognized attribute writeback; refusing to discard unknown shader code')
    if tail.count(' return float4(M.BaseColor,M.Opacity);') != 1:
        raise ValueError('Expected the original Material replay frame projection')
    tail = tail[: stores.start()] + tail[stores.end() :]
    tail = tail.replace(' return float4(M.BaseColor,M.Opacity);', PROJECTIONS[projection])
    # Change only the generated wrapper. Native Material code stays byte-for-byte.
    tail = tail.replace('float4(16,16,1./16,1./16)', f'float4({width},{height},1./{width},1./{height})')
    return (code[:main] + tail).replace(declaration, '', 1)


def prepare_projection(
    project_file,
    destination,
    *,
    cases,
    benchmark_cases=None,
    width=128,
    height=128,
    candidate=None,
    budget_bytes=32 * 1024**2,
    plan_only=False,
    projection='emissive',
):
    """Keep declared files only, estimate trial storage before writing anything.

    This prepares a separate workload. It does not validate a candidate or grant
    a native Material/game performance claim. The full attributes need their own
    exact-output qualification, since unused attributes can be optimized out.
    """
    if type(width) is not int or type(height) is not int or not (1 <= width <= 2048 and 1 <= height <= 2048):
        raise ValueError('Projection dimensions must be integers in 1..2048')
    if type(budget_bytes) is not int or budget_bytes <= 0:
        raise ValueError('A positive storage budget is required')
    project_file, destination = Path(project_file).resolve(), Path(destination).resolve()
    if destination.exists():
        raise ValueError('Choose a new projection destination')
    if destination.is_relative_to(project_file.parent):
        raise ValueError('Projection destination must be outside the input bundle')
    project = load_project(project_file)
    if project['source']['entry'] != 'CysfMain' or project['source']['profile'] != 'ps_6_0':
        raise ValueError('Select a generated Material pixel replay project')
    if project.get('pipeline', {}).get('targets') != [{'name': 'Frame', 'format': 'rgba32_float', 'extent': [16, 16]}]:
        raise ValueError('Expected the original 16x16 float32 Material frame target')
    attributes = [r for r in project['resources'] if r['name'] == 'CysfOutputs']
    if len(attributes) != 1 or any(
        attributes[0].get(k) != v
        for k, v in {
            'type': 'structured_buffer',
            'kind': 'uav',
            'dtype': 'float32',
            'components': 4,
            'count': 2560,
        }.items()
    ):
        raise ValueError('Expected the complete original Material attributes buffer')
    cases = list(cases)
    known = {c['id']: c for c in project['tests']}
    if not cases or len(cases) > 16 or len(set(cases)) != len(cases) or any(c not in known for c in cases):
        raise ValueError('Choose 1..16 distinct existing case IDs')
    benchmark_cases = list(benchmark_cases if benchmark_cases is not None else cases[:1])
    if (
        not benchmark_cases
        or len(set(benchmark_cases)) != len(benchmark_cases)
        or any(c not in cases for c in benchmark_cases)
    ):
        raise ValueError('Benchmark cases must be distinct selected case IDs')
    selected = [copy.deepcopy(known[c]) for c in cases]
    if any(c.get('expected') for c in selected):
        raise ValueError('Explicit output oracles must be regenerated for a changed projection')
    original = confined(project_file.parent, project['source']['file']).read_text(encoding='utf-8-sig')
    projected = _project_source(original, width, height, projection)
    candidate_code = None
    if candidate is not None:
        candidate = Path(candidate).resolve()
        if candidate.stat().st_size > 2 * 1024**2:
            raise ValueError('Candidate exceeds 2 MiB')
        candidate_code = candidate.read_text(encoding='utf-8-sig')
        if candidate_code[candidate_code.index('float4 CysfMain(') :] != original[original.index('float4 CysfMain(') :]:
            raise ValueError('Candidate changed the replay wrapper; qualify it separately first')
        candidate_code = _project_source(candidate_code, width, height, projection)
    source_names = set(source_files(project))
    if 'candidate.hlsl' in source_names:
        raise ValueError('The reserved candidate output name is a source dependency')
    files = source_names - {project['source']['file']}
    for case in selected:
        if 'CysfOutputs' not in case['buffers']:
            raise ValueError('Every case must initialize the attributes buffer')
        del case['buffers']['CysfOutputs']
        case['count'] = width * height
        files.update(v['file'] for v in case['buffers'].values() if 'file' in v)
    if 'candidate.hlsl' in files:
        raise ValueError('The reserved candidate output name is an input dependency')
    sizes = {name: confined(project_file.parent, name).stat().st_size for name in files}
    source_bytes = len(projected.encode('utf-8')) + sum(sizes[n] for n in source_names if n in sizes)
    bundle_bytes = sum(sizes.values()) + len(projected.encode('utf-8')) + len((candidate_code or '').encode('utf-8'))
    largest_input = max(
        (sum(sizes[v['file']] for v in c['buffers'].values() if 'file' in v) for c in selected), default=0
    )
    # Conservative baseline+candidate workload: validation, standalone baseline
    # timing, alternating paired timing, input staging, host/device readbacks.
    executions = 2 * len(cases) + len(benchmark_cases) * (1 + 2 * project['benchmark']['rounds'])
    estimate = (
        4 * bundle_bytes + 4 * source_bytes + executions * (4 * largest_input + 3 * width * height * 16) + 4 * 1024**2
    )
    plan = {
        'scope': f'isolated_{projection}_projection_only',
        'projection': projection,
        'validated': False,
        'benchmarked': False,
        'source_project': str(project_file),
        'source_project_sha256': hashlib.sha256(project_file.read_bytes()).hexdigest(),
        'dimensions': [width, height],
        'cases': cases,
        'benchmark_cases': benchmark_cases,
        'estimated_two_variant_trial_bytes': estimate,
        'budget_bytes': budget_bytes,
        'game_gain_claim': None,
        'limitation': 'Unused Material attributes can be removed by the compiler. Validate all attributes in a separate replay. Timings do not establish native Material or game gains.',
    }
    if estimate > budget_bytes:
        raise ValueError(f'Estimated trial storage {estimate} exceeds budget {budget_bytes}; no files written')
    if plan_only:
        return plan
    destination.mkdir(parents=True)
    for name in sorted(files):
        target = confined(destination, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(confined(project_file.parent, name), target)
    target = confined(destination, project['source']['file'])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(projected, encoding='utf-8', newline='')
    if candidate_code is not None:
        (destination / 'candidate.hlsl').write_text(candidate_code, encoding='utf-8', newline='')
    project['name'] = 'Material emissive/opacity projection'
    project['tests'] = selected
    project['resources'] = [r for r in project['resources'] if r['name'] != 'CysfOutputs']
    project['pipeline']['targets'][0]['extent'] = [width, height]
    project['benchmark']['cases'] = benchmark_cases
    write_json(destination / 'project.cysf.json', project)
    write_json(destination / 'projection-plan.json', plan)
    load_project(destination / 'project.cysf.json')
    return plan
