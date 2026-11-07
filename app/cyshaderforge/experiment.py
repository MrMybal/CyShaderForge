"""Experiment orchestration shared by CLI, UI and CyToolsCore transports."""

from __future__ import annotations
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import platform
from cytools_core import CyToolError
from .backend import Backend
from .history import History, VALID, utc
from .project import snapshot, load_project, materialize, digest, write_json, confined
from .validation import compare_resource, stats, paired_result
from .pipeline import source_files, output_resources, compile_only


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def source_copy(project, src, dst):
    for relative in source_files(project):
        target = confined(dst, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(confined(src, relative), target)


def create_experiment(context, project_file: Path, backend: Backend, conditions: str, *, function_index=None) -> Path:
    if compile_only(load_project(project_file)):
        raise ValueError('Compile-only projects cannot create a validated experiment; use the compile operation')
    root = context.path("experiment/project/project.cysf.json").parent.parent
    project = snapshot(project_file.resolve(), root / "project")
    env = backend.environment()
    with History(root) as h:
        h.set("origin_root", str(root.resolve()))
        h.set("project", project)
        h.set("environment", env)
        h.set("conditions", conditions)
        h.set("created", utc())
        files = {
            p.relative_to(root / "project").as_posix(): digest(p) for p in (root / "project").rglob("*") if p.is_file()
        }
        h.set("bundle_hashes", files)
        h.set(
            "configuration_id",
            fingerprint({"environment": env, "project": project, "inputs": files, "conditions": conditions}),
        )
        vid = evaluate(
            context,
            h,
            backend,
            parent=None,
            candidate=None,
            metadata={"provider": "original", "changes": "Reference source"},
            function_index=function_index,
        )
        if h.get(vid)["status"] != "baseline":
            raise CyToolError("BaselineFailed", h.get(vid)["reason"], details={"experiment": str(root), "variant": vid})
        h.set("baseline", vid)
        h.set("selected", vid)
    return root


def verify_experiment(h: History, backend):
    if h.setting("environment") != backend.environment():
        raise ValueError(
            "Hardware, driver, compiler or worker changed. Create a separate experiment for this configuration."
        )
    for relative, sha in h.setting("bundle_hashes").items():
        if digest(confined(h.root / "project", relative)) != sha:
            raise ValueError(f"Immutable project snapshot changed: {relative}")
    for v in h.variants():
        if (
            v["status"] in VALID
            and digest(h.source_dir(v["id"]) / h.setting("project")["source"]["file"]) != v["source_sha256"]
        ):
            raise ValueError("An immutable variant source was modified")
        if v["status"] in VALID:
            for dependency in [
                f for f in source_files(h.setting('project')) if f != h.setting('project')['source']['file']
            ]:
                hashes = {k.replace("\\", "/"): v for k, v in h.setting("bundle_hashes").items()}
                if digest(h.source_dir(v["id"]) / dependency) != hashes[dependency.replace("\\", "/")]:
                    raise ValueError("An immutable include was modified")


def duplicate_program(h: History, vid: str, compiled: dict):
    """Return the earliest finished variant compiled to the same executable program."""
    from .pipeline import same_executable

    for other in h.variants():
        if other["id"] == vid or other["status"] not in VALID or other["status"] == "baseline":
            continue
        previous = other["result"].get("compilation")
        if previous and same_executable(compiled, previous):
            return other["id"]
    return None


def skipped_benchmark(identical: bool, duplicate: str | None) -> dict:
    return {
        "rounds": [],
        "skipped": True,
        "binary_identical": bool(identical),
        "duplicate_of": duplicate,
        "speedup": None,
        "gain_fraction": None,
        "paired_ratio_cv": None,
        "unstable": False,
        "improved": False,
        "comparable": False,
        "criterion": "identical compiled program; GPU timing is not repeated and cannot establish an optimization gain",
    }


def compare_outputs(project, expected: dict, actual: dict) -> dict:
    checks = {}
    for r in output_resources(project):
        name = r["name"]
        checks[name] = compare_resource(
            Path(expected[name]).read_bytes(), Path(actual[name]).read_bytes(), r, project["comparison"]
        )
    return {"passed": all(c["passed"] for c in checks.values()), "buffers": checks}


def evaluate(
    context,
    h: History,
    backend: Backend,
    *,
    parent: str | None,
    candidate: str | None,
    metadata: dict,
    function_index=None,
) -> str:
    project = h.setting("project")
    source = project["source"]["file"]
    if parent:
        previous = h.get(parent)
        if previous["status"] not in VALID:
            raise ValueError("Parent must be a validated variant")
        original = (h.source_dir(parent) / source).read_text(encoding="utf-8-sig")
    else:
        original = (h.root / "project" / source).read_text(encoding="utf-8-sig")
    code = original if candidate is None else candidate
    if len(code.encode()) > 2 * 1024**2:
        raise ValueError("Candidate exceeds 2 MiB")
    patch = "".join(
        difflib.unified_diff(
            original.splitlines(True), code.splitlines(True), fromfile=parent or "original", tofile="candidate"
        )
    )
    vid = h.add(parent, hashlib.sha256(code.encode()).hexdigest(), metadata)
    directory = h.root / "variants" / vid
    directory.mkdir(parents=True, exist_ok=True)
    source_dir = directory / "source"
    source_copy(project, h.root / "project", source_dir)
    (source_dir / source).write_text(code, encoding="utf-8", newline="")
    (directory / "changes.diff").write_text(patch, encoding="utf-8")
    result = {
        "artifact_root": str(h.root),
        "configuration_id": h.setting("configuration_id"),
        "validation": {},
        "benchmarks": {},
        "environment": h.setting("environment"),
        "conditions": h.setting("conditions"),
    }
    try:
        context.cancellation.check()
        context.log(f"Compiling {vid}")
        if function_index is not None:
            from .function_index import automatic

            result['function_analysis'] = automatic(
                function_index, context, directory / 'functions.json', project=project, source_root=source_dir
            )
        compiled = backend.compile(context, project, source_dir, directory / "shader.bin")
        result["compilation"] = {k: v for k, v in compiled.items() if k != "project"}
        reference = h.get(h.setting("baseline"))["result"] if parent else None
        if reference and compiled.get('spirv_metrics') and reference['compilation'].get('spirv_metrics'):
            from .spirv_metrics import compare

            result['spirv_comparison'] = compare(reference['compilation']['spirv_metrics'], compiled['spirv_metrics'])
        for index, case in enumerate(project["tests"]):
            context.cancellation.check()
            context.progress(5 + 45 * (index + 1) / len(project["tests"]), currentStep=f"Validate {vid}: {case['id']}")
            resources = materialize(project, case, h.root / "project", directory / "validation" / case["id"])
            actual = backend.execute(
                context, compiled, case, resources, benchmark=False, directory=directory / 'validation' / case['id']
            )
            validation = {
                "outputs": actual["outputs"],
                "groups": actual["groups"],
                "threads": actual["threads"],
                "passed": True,
            }
            for extra in ('execution_conditions', 'transport'):
                if extra in actual:
                    validation[extra] = actual[extra]
            if reference:
                ref = reference["validation"][case["id"]]
                validation.update(compare_outputs(project, ref["outputs"], actual["outputs"]))
                if not project["constraints"]["allow_thread_group_change"] and actual["threads"] != ref["threads"]:
                    validation.update(passed=False, reason="Thread group change is forbidden")
            else:
                # A nonfinite output in a non-benchmark case must not become a
                # valid reference simply because no CPU oracle was supplied.
                validation.update(compare_outputs(project, actual['outputs'], actual['outputs']))
            if case.get("expected"):
                oracles = {name: str(confined(h.root / "project", file)) for name, file in case["expected"].items()}
                if set(oracles) != set(actual["outputs"]):
                    raise ValueError("Expected outputs must cover every UAV")
                validation["oracle"] = compare_outputs(project, oracles, actual["outputs"])
                validation["passed"] &= validation["oracle"]["passed"]
            result["validation"][case["id"]] = validation
        if not all(c["passed"] for c in result["validation"].values()):
            h.finish(vid, "rejected_validation", "At least one tested output or dispatch constraint differs", result)
            return vid
        config = project["benchmark"]
        benchmark_cases = [c for c in project["tests"] if c["id"] in config["cases"]]
        baseline_compiled = None
        if parent:
            baseline_id = h.setting("baseline")
            baseline = h.get(baseline_id)
            baseline_compiled = {**baseline["result"]["compilation"], "project": project}
            artifact = baseline_compiled.get("artifact", baseline_compiled.get("dxil"))
            if digest(Path(artifact)) != baseline_compiled["sha256"]:
                raise ValueError("Baseline artifact changed")
            for item in baseline_compiled.get('pipeline', {}).get('stages', {}).values():
                if digest(Path(item['artifact'])) != item['sha256']:
                    raise ValueError('Baseline pipeline stage artifact changed')
        from .pipeline import same_program, same_executable

        identical = bool(parent) and same_executable(compiled, baseline_compiled)
        if parent:
            result['binary_identical_to_reference'] = identical
            if identical and not same_program(compiled, baseline_compiled):
                result['identity'] = 'spirv_without_debug_instructions'
        duplicate = None if not parent or identical else duplicate_program(h, vid, compiled)
        if duplicate:
            result['duplicate_of'] = duplicate
        if identical or duplicate:
            # The GPU executes exactly the same program as an already measured
            # node: repeating paired timings costs GPU time and cannot add a gain.
            for case in benchmark_cases:
                result["benchmarks"][case["id"]] = skipped_benchmark(identical, duplicate)
            if identical:
                reason = "Correct on tested cases; compiled program identical to reference; benchmark skipped, no optimization gain"
            else:
                reason = f"Correct on tested cases; compiled program identical to variant {duplicate}; benchmark skipped, see that variant"
            h.finish(vid, "valid_intermediate", reason, result)
            context.log(
                f"{vid}: valid_intermediate (benchmark skipped, {'reference' if identical else duplicate} binary)"
            )
            return vid
        for ci, case in enumerate(benchmark_cases):
            rounds = []
            for ri in range(config["rounds"] if parent else 1):
                pair = {"order": ["baseline", "candidate"] if ri % 2 == 0 else ["candidate", "baseline"]}
                for role in pair["order"] if parent else ["candidate"]:
                    context.cancellation.check()
                    context.progress(
                        50 + 45 * (ci + (ri + 1) / config["rounds"]) / len(benchmark_cases),
                        currentStep=f"GPU {case['id']} / {ri + 1} / {role}",
                    )
                    run_dir = directory / "benchmark" / case["id"] / str(ri) / role
                    resources = materialize(project, case, h.root / "project", run_dir)
                    measured = backend.execute(
                        context,
                        baseline_compiled if role == "baseline" else compiled,
                        case,
                        resources,
                        benchmark=True,
                        directory=run_dir,
                    )
                    # Check post-benchmark output too: initialization and repeats must preserve semantics.
                    expected = (reference or result)["validation"][case["id"]]["outputs"]
                    check = compare_outputs(project, expected, measured["outputs"])
                    if not check["passed"]:
                        raise ValueError("Output changed during repeated benchmark")
                    summary = stats(measured["samples_us"], config["max_cv"])
                    pair[role] = summary
                    write_json(
                        run_dir / "measurement.json",
                        {
                            **measured,
                            "statistics": summary,
                            "validation": check,
                            'pass_statistics': {
                                name: stats(samples, config['max_cv'])
                                for name, samples in measured.get('pass_samples_us', {}).items()
                            },
                        },
                    )
                rounds.append(pair)
            result["benchmarks"][case["id"]] = (
                paired_result(rounds, config["min_gain"], config["max_cv"], binary_identical=identical)
                if parent
                else rounds[0]["candidate"]
            )
        if not parent:
            status, reason = "baseline", "Original validated and measured; reference outputs saved"
        elif any(b["unstable"] for b in result["benchmarks"].values()):
            status, reason = (
                "valid_unstable",
                "Correct on tested cases; excessive performance dispersion or timestamps below measurable resolution",
            )
        elif all(b["improved"] for b in result["benchmarks"].values()):
            status, reason = (
                "valid_improved",
                "Correct on tested cases; measured gain on every benchmark case and paired round",
            )
        else:
            status, reason = (
                "valid_intermediate",
                (
                    "Correct on tested cases; compiled program identical to reference; no optimization gain"
                    if identical
                    else "Correct on tested cases; no consistent gain across every benchmark case"
                ),
            )
        h.finish(vid, status, reason, result)
        if status == "valid_improved":
            h.set("selected", vid)
        context.log(f"{vid}: {status}")
        return vid
    except Exception as exc:
        code = getattr(exc, "code", "")
        status = "cancelled" if code == "Cancelled" else "timeout" if code == "Timeout" else "rejected_error"
        result["error"] = {"type": type(exc).__name__, "code": code, "message": str(exc)}
        h.finish(vid, status, str(exc), result)
        if code in ("Cancelled", "Timeout"):
            raise
        return vid


def add_candidate(context, root, backend, code, parent=None, metadata=None, *, function_index=None):
    with History(Path(root)) as h:
        verify_experiment(h, backend)
        return evaluate(
            context,
            h,
            backend,
            parent=parent or h.setting("selected"),
            candidate=code,
            metadata=metadata or {"provider": "manual"},
            function_index=function_index,
        )


def report(root: Path) -> dict:
    with History(root, writable=False) as h:
        variants = h.variants()
        rankings = []
        for v in variants:
            if v["status"] in VALID:
                benchmarks = v['result'].get('benchmarks', {})
                comparable = bool(benchmarks) and all(
                    b.get('comparable', True) and not b.get('under_resolution', False) for b in benchmarks.values()
                )
                gain = min((b.get('gain_fraction', 0) for b in benchmarks.values()), default=0) if comparable else None
                rankings.append(
                    {
                        "variant": v["id"],
                        "status": v["status"],
                        "minimum_case_gain": gain,
                        'performance_comparable': comparable,
                    }
                )
        return {
            "schemaVersion": 1,
            "project": h.setting("project"),
            "created": h.setting("created"),
            "configuration_id": h.setting("configuration_id"),
            "environment": h.setting("environment"),
            "conditions": h.setting("conditions"),
            "baseline": h.setting("baseline"),
            "selected": h.setting("selected"),
            "rankings": sorted(
                rankings,
                key=lambda r: r['minimum_case_gain'] if r['minimum_case_gain'] is not None else float('-inf'),
                reverse=True,
            ),
            "variants": variants,
            "scope": "Empirical equivalence on listed tests only; no universal proof or whole-game gain",
        }


def export_variant(root: Path, destination: Path, vid=None) -> Path:
    # Unique target required: never merge exports or overwrite an existing folder.
    if destination.exists():
        raise ValueError("Export destination already exists; choose a new directory")
    with History(root, writable=False) as h:
        vid = vid or h.setting("selected")
        variant = h.get(vid)
        if variant["status"] not in VALID:
            raise ValueError("Rejected, interrupted or unvalidated variants cannot be exported")
        source = h.setting("project")["source"]["file"]
        if digest(h.source_dir(vid) / source) != variant["source_sha256"]:
            raise ValueError("Source integrity check failed")
        compilation = variant["result"]["compilation"]
        binary = Path(compilation.get("artifact", compilation.get("dxil")))
        if digest(binary) != compilation["sha256"]:
            raise ValueError("Compiled artifact integrity check failed")
        for relative, sha in h.setting("bundle_hashes").items():
            if digest(confined(root / "project", relative)) != sha:
                raise ValueError("Project snapshot integrity check failed")
        for dependency in [f for f in source_files(h.setting('project')) if f != source]:
            hashes = {k.replace("\\", "/"): v for k, v in h.setting("bundle_hashes").items()}
            if digest(h.source_dir(vid) / dependency) != hashes[dependency.replace("\\", "/")]:
                raise ValueError("Include integrity check failed")
        for item in compilation.get('pipeline', {}).get('stages', {}).values():
            if digest(Path(item['artifact'])) != item['sha256']:
                raise ValueError('Pipeline artifact integrity check failed')
        shutil.copytree(root / "project", destination / "project")
        source_copy(h.setting("project"), h.source_dir(vid), destination / "project")
        binary_name = "shader." + compilation.get("format", "dxil")
        shutil.copyfile(binary, destination / binary_name)
        for name, item in compilation.get('pipeline', {}).get('stages', {}).items():
            artifact = Path(item['artifact'])
            target = destination / 'pipeline' / (name + '.' + compilation['format'])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(artifact, target)
        shutil.copyfile(root / "variants" / vid / "changes.diff", destination / "changes.diff")
        # Preserve a complete resumable graph using SQLite's consistent online backup.
        saved = destination / "experiment"
        saved.mkdir(parents=True)
        import sqlite3

        with sqlite3.connect(saved / "history.sqlite3") as db:
            h.db.backup(db)
        shutil.copytree(root / "project", saved / "project")
        shutil.copytree(root / "variants", saved / "variants")
        exported_report = report(root)

        def portable(value):
            if isinstance(value, dict):
                return {k: portable(v) for k, v in value.items()}
            if isinstance(value, list):
                return [portable(v) for v in value]
            if isinstance(value, str) and (value.startswith(str(root) + "\\") or value.startswith(str(root) + "/")):
                return "experiment/" + str(Path(value).relative_to(root)).replace("\\", "/")
            return value

        write_json(destination / "report.json", portable(exported_report))
        # Preserve raw GPU samples and output evidence, independent of the runtime's retention.
        # The experiment subfolder holds raw samples, compiler logs and outputs for every node.
        write_json(
            destination / "integration-result.json",
            {
                "schemaVersion": 1,
                "variant": vid,
                "parent": variant["parent"],
                "configuration_id": h.setting("configuration_id"),
                "original_sha256": h.get(h.setting("baseline"))["source_sha256"],
                "candidate_sha256": variant["source_sha256"],
                "source": f"project/{source}",
                "patch": "changes.diff",
                "report": "report.json",
                "integration": h.setting("project").get("integration", {}),
                "application": "Review patch, apply to owned sources, recompile and validate in the host",
            },
        )
    write_json(
        destination / "checksums.json",
        {str(p.relative_to(destination)): digest(p) for p in destination.rglob("*") if p.is_file()},
    )
    return destination
