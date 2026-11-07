"""Versioned, bounded file bundles and scalar buffer fixtures."""

from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import struct
import random
import shutil
from collections import Counter
from jsonschema import Draft202012Validator
from .resources import (
    SCALARS,
    category,
    byte_size,
    fixture_bytes,
    validate_resource,
    validate_bindings,
    subresources,
    stride,
)
from .pipeline import source_files, validate_pipeline, graphics, raytracing, compile_only, validate_draw_inputs

ROOT = Path(__file__).resolve().parents[2]
TYPES = SCALARS


def _hlsl_code_only(text):
    return re.sub(
        r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\r\n]*|/\*[\s\S]*?\*/''',
        lambda match: ' ' + '\n' * match[0].count('\n'),
        text,
    )


def _approximate_calls(code):
    calls = []
    for match in re.finditer(r'\b(rcp|rsqrt|mad)\s*\(', code):
        depth = 1
        end = match.end()
        while end < len(code) and depth:
            depth += (code[end] == '(') - (code[end] == ')')
            end += 1
        if depth:
            raise ValueError('Unclosed approximate intrinsic call')
        calls.append(re.sub(r'\s+', '', code[match.start() : end]))
    return calls


def _precision_uses(code):
    """Record original declarations/casts/constructors, including vector types.

    This is a conservative source constraint, supplementary to output validation.
    An allowance never grants additional occurrences of the same expression.
    """
    uses = []
    for match in re.finditer(r'\b(?:half|min16float|min10float|float16_t|double)(?:[1-4](?:x[1-4])?)?\b', code):
        tail = code[match.end() :]
        following = re.match(r'\s*([A-Za-z_]\w*)', tail)
        if following:
            uses.append(match[0] + ' ' + following[1])
        elif tail.lstrip().startswith('('):
            start = match.end() + len(tail) - len(tail.lstrip())
            end = start + 1
            depth = 1
            while end < len(code) and depth:
                depth += (code[end] == '(') - (code[end] == ')')
                end += 1
            if depth:
                raise ValueError('Unclosed precision constructor')
            uses.append(re.sub(r'\s+', '', code[match.start() : end]))
        elif tail.lstrip().startswith(')') and code[: match.start()].rstrip().endswith('('):
            uses.append('(' + match[0] + ')')
        else:
            # Do not silently permit unfamiliar template/alias syntax.
            raise ValueError('Unsupported precision type use')
    return uses


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Rename within the same volume; interrupted writes never replace a valid record.
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def confined(root: Path, relative: str) -> Path:
    p = (root / relative).resolve()
    if Path(relative).is_absolute() or not p.is_relative_to(root.resolve()):
        raise ValueError(f"Bundle path escapes project: {relative}")
    return p


def load_project(file: Path) -> dict:
    project = json.loads(file.read_text(encoding="utf-8-sig"))
    version = project.get('schemaVersion')
    if version not in (1, 2):
        raise ValueError('Unknown project schema version')
    schema = json.loads(
        (
            Path(__file__).parent
            / ('schemas/project-v2.schema.json' if version == 2 else 'schemas/project.schema.json')
        ).read_text()
    )
    Draft202012Validator(schema).validate(project)
    resources = project["resources"]
    from .ray_contract import validate_indices

    validate_indices(resources)
    validate_bindings(resources)
    validate_pipeline(project)
    if not graphics(project) and not compile_only(project) and not any(r["kind"] == "uav" for r in resources):
        raise ValueError("At least one observable UAV is required")
    if version == 2:
        for resource in resources:
            validate_resource(resource)
    ids = [c["id"] for c in project["tests"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate test IDs")
    if not set(project["benchmark"]["cases"]).issubset(ids) or (
        not compile_only(project) and (not ids or not project['benchmark']['cases'])
    ):
        raise ValueError("Benchmark cases must name tested fixtures")
    for case in project["tests"]:
        expected_names = {r['name'] for r in resources if category(r) != 'sampler'}
        if set(case["buffers"]) != expected_names:
            raise ValueError(f"Test {case['id']}: supply every data resource")
        if case['constants'] and any(
            r['kind'] == 'cbv' and r['register'] == 0 and r.get('space', 0) == 0 for r in resources
        ):
            raise ValueError('b0 constants conflict with constant_buffer resource')
        if "groups" in case and "elements" in case:
            raise ValueError("Choose groups or elements")
        if raytracing(project) and 'groups' in case:
            raise ValueError('Ray cases use elements for ray dimensions, not thread groups')
        if graphics(project) and ('groups' in case or 'elements' in case):
            raise ValueError('Raster cases use pipeline.draw, not dispatch dimensions')
        for r in resources:
            if category(r) == 'sampler':
                continue
            size = byte_size(r, case)
            if size > 512 * 1024**2:
                raise ValueError('Resource exceeds 512 MiB')
            fixture = case["buffers"][r["name"]]
            if "file" in fixture:
                p = confined(file.parent, fixture["file"])
                if not p.is_file() or p.stat().st_size != size:
                    raise ValueError(f"Invalid fixture: {p}; expected {size} bytes")
    for f in source_files(project):
        p = confined(file.parent, f)
        if not p.is_file() or p.stat().st_size > 2 * 1024**2:
            raise ValueError(f"Missing/oversized source: {f}")
    return project


def check_source(project, source_dir: Path):
    """The v1 source bundle uses literal relative includes; no external include paths."""
    source = project["source"]
    files = source_files(project)
    declared = {confined(source_dir, f) for f in files}
    texts = []
    for f in files:
        p = confined(source_dir, f)
        text = p.read_text(encoding="utf-8-sig")
        texts.append(text)
        for line in text.splitlines():
            if re.match(r"\s*#\s*include\b", line):
                m = re.fullmatch(r'\s*#\s*include\s*"([^"\n]+)"\s*(?://.*)?', line)
                if not m:
                    raise ValueError("Only literal quoted includes are supported in v1")
                included = (p.parent / m[1]).resolve()
                if included not in declared:
                    raise ValueError(f"Include not declared in source.dependencies: {m[1]}")
    combined = "\n".join(texts)
    # HLSL comments and quoted include/pragma text do not declare numeric types or calls.
    # Leave a separator so removing a comment cannot merge adjacent identifiers.
    code = _hlsl_code_only(combined)
    c = project["constraints"]
    if not c["allow_precision_change"]:
        preserved = Counter()
        for expression in c.get('preserved_precision_uses', []):
            literal = _hlsl_code_only(expression).strip()
            uses = _precision_uses(literal)
            if not uses or re.sub(r'\s+', '', literal) != re.sub(r'\s+', '', uses[0]):
                raise ValueError(
                    'Preserved precision use must be one original declaration type/name, cast or constructor'
                )
            preserved.update([uses[0]])
        if Counter(_precision_uses(code)) - preserved:
            raise ValueError("Precision-changing types are forbidden except for explicitly preserved original uses")
    if not c["allow_approximation"]:
        preserved = Counter()
        for expression in c.get('preserved_intrinsic_calls', []):
            literal = _hlsl_code_only(expression)
            calls = _approximate_calls(literal)
            if not calls or re.sub(r'\s+', '', literal) != calls[0]:
                raise ValueError('Preserved intrinsic must be one complete original call expression')
            preserved.update([calls[0]])
        if Counter(_approximate_calls(code)) - preserved:
            raise ValueError("Approximate intrinsics are forbidden except for explicitly preserved original calls")
    for token in c.get("forbidden_tokens", []):
        if token in combined:
            raise ValueError(f"Forbidden token: {token}")
    for token in c.get("required_tokens", []):
        if token not in combined:
            raise ValueError(f"Required token missing: {token}")


def snapshot(file: Path, destination: Path) -> dict:
    project = load_project(file)
    files = set(source_files(project))
    for case in project["tests"]:
        files.update(v["file"] for v in case["buffers"].values() if "file" in v)
        files.update(case.get("expected", {}).values())
    if sum(confined(file.parent, f).stat().st_size for f in files) > 512 * 1024**2:
        raise ValueError("Bundle exceeds 512 MiB")
    for f in files:
        src, dst = confined(file.parent, f), confined(destination, f)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    check_source(project, destination)
    write_json(destination / "project.cysf.json", project)
    return project


def materialize(project: dict, case: dict, source_root: Path, directory: Path) -> list[dict]:
    directory.mkdir(parents=True, exist_ok=True)
    result = []
    for resource in project["resources"]:
        if category(resource) == 'sampler':
            result.append(resource.copy())
            continue
        name = resource['name']
        fixture = case["buffers"][name]
        target = directory / f"{name}.input.bin"
        if "file" in fixture:
            shutil.copyfile(confined(source_root, fixture["file"]), target)
        else:
            target.write_bytes(fixture_bytes(resource, case, fixture))
        if target.stat().st_size != byte_size(resource, case):
            raise ValueError("Fixture byte length differs from resource layout")
        if category(resource) == 'acceleration_structure':
            import math

            if any(not math.isfinite(v[0]) for v in struct.iter_unpack('<f', target.read_bytes())):
                raise ValueError('Ray geometry vertices must be finite float32')
            if resource.get('geometry') == 'aabbs':
                if any(any(v[i] > v[i + 3] for i in range(3)) for v in struct.iter_unpack('<6f', target.read_bytes())):
                    raise ValueError('Ray AABB minimum exceeds maximum')
        native = {
            **resource,
            'stride': stride(resource),
            'input': str(target),
            'output': str(directory / f'{name}.output.bin'),
        }
        if category(resource) == 'texture':
            native['subresources'] = subresources(resource)
        result.append(native)
    by_name = {r['name']: r for r in result}
    for r in result:
        if 'indices' not in r:
            continue
        index = by_name[r['indices']]
        data = Path(index['input']).read_bytes()
        fmt = '<H' if index['dtype'] == 'uint16' else '<I'
        if any(i[0] >= r['count'] for i in struct.iter_unpack(fmt, data)):
            raise ValueError('AS index references a vertex outside the supplied buffer')
        r.update(index_input=index['input'], index_dtype=index['dtype'], index_count=index['count'])
    validate_draw_inputs(project, case, result)
    return result
