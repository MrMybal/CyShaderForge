import argparse
import json
from pathlib import Path
import sys
import time
from .app_paths import DATA_DIR
from .tool import create_runtime
from .strategies import STRATEGIES
from .identity import local_actor
from .jobs import CyToolError
from .tool_cli import add_json_arguments, call_remote, params, print_json, remote_request, run_job


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(prog="cysf", description="CyShaderForge — measured HLSL GPU experiments")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR / "jobs")
    parser.add_argument("--connect", help="Use an open editor or service at its loopback /v1 URL")
    parser.add_argument(
        '--memory-dir',
        type=Path,
        default=None,
        help='Persistent transformation memory (default CYSF_MEMORY_DIR or data/transformation-memory)',
    )
    parser.add_argument(
        '--function-index-dir',
        type=Path,
        default=None,
        help='Persistent HLSL function index (default CYSF_FUNCTION_INDEX_DIR or data/function-index)',
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser('list-operations', help='List the shared operation catalogue')
    describe = sub.add_parser('describe-operation', help='Show one operation and its input and output schemas')
    describe.add_argument('operation')
    invoke = sub.add_parser('invoke', help='Execute an operation using JSON arguments')
    invoke.add_argument('operation')
    add_json_arguments(invoke)
    scan = sub.add_parser('functions-scan', help='Detect repeated and similar functions without a GPU')
    scan.add_argument('sources', nargs='+')
    scan.add_argument('--context-file', default='')
    query = sub.add_parser('functions-query')
    query.add_argument('--query', default='')
    query.add_argument('--limit', type=int, default=20)
    query.add_argument('--minimum-similarity', type=float, default=0.85)
    plan = sub.add_parser('functions-plan')
    plan.add_argument('sources', nargs='+')
    plan.add_argument('--roots', nargs='*', default=[])
    record = sub.add_parser('functions-record')
    record.add_argument('experiment')
    record.add_argument('variant')
    record.add_argument('function_id')
    record.add_argument('--contract-file', required=True)
    library = sub.add_parser('functions-library')
    library.add_argument('--function-id', default='')
    apply = sub.add_parser('functions-apply')
    apply.add_argument('key')
    apply.add_argument('source')
    apply.add_argument('destination')
    fixture = sub.add_parser('functions-fixture')
    fixture.add_argument('source')
    fixture.add_argument('function_id')
    fixture.add_argument('destination')
    fixture.add_argument('--rows', type=int, default=1024)
    fixture.add_argument('--seed', type=int, default=755031)
    fixture.add_argument('--domains-file', default='')
    spirv = sub.add_parser('spirv-inspect')
    spirv.add_argument('artifact')
    spirv.add_argument('--encoding', choices=['spv', 'uncompressed_rhi_shader_code_v1'], default='spv')
    spirv.add_argument('--reference', default='')
    spirv.add_argument('--reference-encoding', choices=['spv', 'uncompressed_rhi_shader_code_v1'], default='spv')
    devices = sub.add_parser("devices")
    devices.add_argument("--backend", choices=["d3d12", "vulkan"], default="d3d12")
    caps = sub.add_parser('capabilities')
    caps.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    caps.add_argument('--adapter', type=int, default=0)
    run = sub.add_parser("run")
    run.add_argument("project")
    run.add_argument("--conditions", default="Unspecified load/power/thermal conditions")
    compile = sub.add_parser('compile')
    compile.add_argument('project')
    compile.add_argument('--destination', default='')
    candidate = sub.add_parser("candidate")
    candidate.add_argument("experiment")
    candidate.add_argument("source")
    candidate.add_argument("--parent", default="")
    search = sub.add_parser("optimize")
    search.add_argument("experiment")
    search.add_argument("--parent", default="")
    search.add_argument("--iterations", type=int, default=3)
    search.add_argument("--strategies", nargs="+", choices=list(STRATEGIES))
    search.add_argument("--url", default="")
    search.add_argument("--model", default="")
    search.add_argument("--llm-timeout", type=int, default=120)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("experiment")
    prepare.add_argument("--parent", default="")
    prepare.add_argument("--strategy", choices=list(STRATEGIES), default="loop_unroll")
    for name in ("inspect", "select", "export"):
        p = sub.add_parser(name)
        p.add_argument("experiment")
        if name == "select":
            p.add_argument("variant")
        if name == "export":
            p.add_argument("destination")
            p.add_argument("--variant", default="")
    for p in (compile, run, candidate, search):
        p.add_argument("--backend", choices=["auto", "d3d12", "vulkan"], default="auto")
        p.add_argument("--adapter", type=int, default=0)
        p.add_argument("--worker-timeout", type=int, default=60)
        p.add_argument("--debug", action="store_true")
    for p in (devices, caps, compile, run, candidate, search):
        p.add_argument('--execution-target', choices=['desktop', 'android'], default='desktop')
        p.add_argument(
            '--android-device', default='', help='ADB selector; empty requires exactly one authorized device'
        )
    ui = sub.add_parser('unreal-import')
    ui.add_argument('capture')
    ui.add_argument('--destination', default='')
    up = sub.add_parser('unreal-prepare')
    up.add_argument('experiment')
    up.add_argument('--parent', default='')
    up.add_argument('--strategy', choices=list(STRATEGIES), default='redundant_math')
    up.add_argument('--scene', default='')
    un = sub.add_parser('unreal-propose')
    un.add_argument('experiment')
    un.add_argument('source')
    un.add_argument('--parent', default='')
    un.add_argument('--engine', dest='engine_root', required=True)
    un.add_argument('--host-project', required=True)
    un.add_argument('--worker-timeout', type=int, default=300)
    ux = sub.add_parser('unreal-export')
    ux.add_argument('experiment')
    ux.add_argument('destination')
    ur = sub.add_parser('unreal-inspect')
    ur.add_argument('experiment')
    uc = sub.add_parser('unreal-capture')
    uc.add_argument(
        'kind',
        choices=[
            'catalog',
            'assets',
            'material_target',
            'global',
            'material',
            'debug_dump',
            'global_demo',
            'material_demo',
            'material_fixture',
            'material_parameters_fixture',
            'material_texture_fixture',
            'material_mips_fixture',
            'material_trilinear_fixture',
            'material_array_fixture',
        ],
    )
    uc.add_argument('--engine', dest='engine_root', required=True)
    uc.add_argument('--host-project', required=True)
    uc.add_argument('--destination', default='')
    uc.add_argument('--worker-timeout', type=int, default=300)
    uc.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    uc.add_argument('--adapter', type=int, default=0)
    uc.add_argument(
        '--material-inputs-file',
        default='',
        help='Controlled linear emissive input suite v1 JSON; material_parameters_fixture only',
    )
    uc.add_argument(
        '--material-texture-inputs-file',
        default='',
        help='Controlled texture Material input suite v1 JSON; point, bilinear or trilinear Material fixtures',
    )
    for option in ('shader-type', 'material', 'source', 'shader-format', 'stage', 'entry', 'family', 'shader-pipeline'):
        uc.add_argument('--' + option)
    uc.add_argument('--permutation', type=int, default=0)
    uc.add_argument('--vertex-factory')
    uc.add_argument('--feature-level', choices=['sm5', 'sm6'], default='sm6')
    cs = sub.add_parser('unreal-capture-set')
    cs.add_argument('selection_file')
    cs.add_argument('--engine', dest='engine_root', required=True)
    cs.add_argument('--host-project', required=True)
    cs.add_argument('--destination', default='')
    cs.add_argument('--worker-timeout', type=int, default=300)
    us = sub.add_parser('unreal-stage')
    us.add_argument('experiment')
    us.add_argument('variant')
    us.add_argument('destination')
    us.add_argument('--validation-id', default='')
    oi = sub.add_parser('unreal-override-install')
    oi.add_argument('package')
    oi.add_argument('--engine', dest='engine_root', required=True)
    oi.add_argument('--host-project', required=True)
    oi.add_argument('--worker-timeout', type=int, default=300)
    ore = sub.add_parser('unreal-override-rollback')
    ore.add_argument('--host-project', required=True)
    ore.add_argument('--transaction', required=True)
    cook = sub.add_parser('unreal-cook')
    cook.add_argument('maps', nargs='+')
    cook.add_argument('--destination', default='')
    cook.add_argument('--engine', dest='engine_root', required=True)
    cook.add_argument('--host-project', required=True)
    cook.add_argument('--capture-filter', default='')
    cook.add_argument('--required-contexts', nargs='*', default=[])
    cook.add_argument('--worker-timeout', type=int, default=1800)
    cook.add_argument('--target-platform', choices=['Windows', 'Android_ASTC'], default='Windows')
    game = sub.add_parser('unreal-runtime-run')
    game.add_argument('game_executable')
    game.add_argument('--project', default='')
    game.add_argument('--destination', default='')
    game.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    game.add_argument('--adapter', type=int, default=0)
    game.add_argument('--expected-output-hash', default='')
    game.add_argument('--allow-uncooked', dest='require_cooked', action='store_false')
    game.add_argument('--worker-timeout', type=int, default=300)
    qa = sub.add_parser('unreal-android-run')
    qa.add_argument('apk')
    qa.add_argument('--destination', default='')
    qa.add_argument('--android-device', default='')
    qa.add_argument('--mode', choices=['compute', 'scene', 'buffer', 'texture'], default='compute')
    qa.add_argument('--map', default='/Game/CysfScene/Scene')
    qa.add_argument('--xr', action='store_true')
    qa.add_argument('--expected-output-hash', default='')
    qa.add_argument('--worker-timeout', type=int, default=300)
    qp = sub.add_parser('unreal-android-package')
    qp.add_argument('--engine', dest='engine_root', required=True)
    qp.add_argument('--host-project', required=True)
    qp.add_argument('--destination', default='')
    qp.add_argument('--maps', nargs='+', default=['/Game/CysfScene/Scene'])
    qp.add_argument('--skip-build', action='store_true')
    qp.add_argument('--worker-timeout', type=int, default=1800)
    qv = sub.add_parser('unreal-android-validate')
    qv.add_argument('experiment')
    qv.add_argument('--variant', default='')
    qv.add_argument('--baseline-apk', required=True)
    qv.add_argument('--candidate-apk', required=True)
    qv.add_argument('--android-device', default='')
    qv.add_argument('--worker-timeout', type=int, default=300)
    qm = sub.add_parser('unreal-android-scene-validate')
    qm.add_argument('experiment')
    qm.add_argument('--variant', default='')
    qm.add_argument('--probe-variant', required=True)
    qm.add_argument('--apk', required=True)
    qm.add_argument('--map', required=True)
    qm.add_argument('--material', required=True)
    qm.add_argument('--android-device', default='')
    qm.add_argument('--worker-timeout', type=int, default=180)
    qm.add_argument('--xr', action='store_true')
    qm.add_argument('--channel-tolerance', type=int, default=1)
    qm.add_argument('--probe-min-pixels', type=int, default=16)
    for android_scene in (qa, qm):
        android_scene.add_argument('--scene-plan', dest='android_scene_plan_file', default='')
    qb = sub.add_parser('unreal-android-buffer-validate')
    qb.add_argument('experiment')
    qb.add_argument('--variant', default='')
    qb.add_argument('--apk', required=True)
    qb.add_argument('--compute-plan', dest='compute_plan_file', required=True)
    qb.add_argument('--android-device', default='')
    qb.add_argument('--worker-timeout', type=int, default=180)
    qt = sub.add_parser('unreal-android-texture-validate')
    qt.add_argument('experiment')
    qt.add_argument('--variant', default='')
    qt.add_argument('--apk', required=True)
    qt.add_argument('--compute-plan', dest='compute_plan_file', required=True)
    qt.add_argument('--android-device', default='')
    qt.add_argument('--worker-timeout', type=int, default=180)
    qa.add_argument('--compute-plan', dest='compute_plan_file', default='')
    uw = sub.add_parser('unreal-workloads')
    uw.add_argument('--experiment', default='')
    uv = sub.add_parser('unreal-validate')
    uv.add_argument('experiment')
    uv.add_argument('--variant', default='')
    uv.add_argument('--engine', dest='engine_root', required=True)
    uv.add_argument('--host-project', required=True)
    uv.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    uv.add_argument('--adapter', type=int, default=0)
    uv.add_argument('--worker-timeout', type=int, default=300)
    uv.add_argument(
        '--workload',
        choices=[
            'auto',
            'controlled_global_v1',
            'controlled_runtime_global_v1',
            'controlled_vertex_v1',
            'controlled_pixel_v1',
            'controlled_material_v1',
            'controlled_material_parameters_v1',
            'controlled_material_texture_v1',
            'controlled_material_mips_v1',
            'controlled_material_trilinear_v1',
            'controlled_material_array_v1',
        ],
        default='auto',
    )
    sf = sub.add_parser('unreal-scene-fixture')
    sf.add_argument('--destination', default='')
    sf.add_argument('--kind', choices=['surface', 'lit', 'post_process', 'post_process_uv'], default='surface')
    sc = sub.add_parser('unreal-scene-capture')
    sc.add_argument('plan_file')
    sc.add_argument('--destination', default='')
    si = sub.add_parser('unreal-scene-inspect')
    si.add_argument('scene')
    se = sub.add_parser('unreal-scene-export')
    se.add_argument('scene')
    se.add_argument('destination')
    sv = sub.add_parser('unreal-scene-validate')
    sv.add_argument('experiment')
    sv.add_argument('--variant', default='')
    sv.add_argument('--probe-variant', required=True)
    sv.add_argument('--scene', required=True)
    for scene_command in (sf, sc, sv):
        scene_command.add_argument('--engine', dest='engine_root', required=True)
        scene_command.add_argument('--host-project', required=True)
        scene_command.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
        scene_command.add_argument('--adapter', type=int, default=0)
        scene_command.add_argument('--worker-timeout', type=int, default=300)
    for scene_capture_command in (sf, sc):
        scene_capture_command.add_argument('--feature-level', choices=['sm5', 'sm6'], default='sm6')
    ss = sub.add_parser('unreal-scene-suite-create')
    ss.add_argument('items_file')
    ss.add_argument('--destination', default='')
    ss.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    ss.add_argument('--adapter', type=int, default=0)
    sr = sub.add_parser('unreal-scene-suite-run')
    sr.add_argument('suite')
    sr.add_argument('--engine', dest='engine_root', required=True)
    sr.add_argument('--host-project', required=True)
    sr.add_argument('--worker-timeout', type=int, default=300)
    sr.add_argument('--max-items', type=int, default=16)
    sr.add_argument('--retry-errors', action='store_true')
    sx = sub.add_parser('unreal-scene-suite-inspect')
    sx.add_argument('suite')
    so = sub.add_parser('unreal-scene-suite-export')
    so.add_argument('suite')
    so.add_argument('destination')
    ac = sub.add_parser('unreal-android-campaign-create')
    ac.add_argument('items_file')
    ac.add_argument('--destination', default='')
    ar = sub.add_parser('unreal-android-campaign-run')
    ar.add_argument('campaign')
    ar.add_argument('--android-device', default='')
    ar.add_argument('--worker-timeout', type=int, default=180)
    ar.add_argument('--max-items', type=int, default=16)
    ar.add_argument('--retry-errors', action='store_true')
    ai = sub.add_parser('unreal-android-campaign-inspect')
    ai.add_argument('campaign')
    av = sub.add_parser('unreal-android-campaign-preview')
    av.add_argument('campaign')
    av.add_argument('--max-items', type=int, default=16)
    av.add_argument('--retry-errors', action='store_true')
    ae = sub.add_parser('unreal-android-campaign-export')
    ae.add_argument('campaign')
    ae.add_argument('destination')
    uj = sub.add_parser('unreal-jobs')
    uj.add_argument('source')
    uj.add_argument('--query', default='')
    uj.add_argument('--limit', type=int, default=100)
    uj.add_argument('--offset', type=int, default=0)
    uj.add_argument('--permutation', type=int)
    for option in ('family', 'stage', 'shader-type', 'vertex-factory'):
        uj.add_argument('--' + option, default='')
    cb = sub.add_parser('unreal-compile-batch')
    cb.add_argument('source')
    cb.add_argument('--engine', dest='engine_root', required=True)
    cb.add_argument('--host-project', required=True)
    cb.add_argument('--destination', default='')
    cb.add_argument('--worker-timeout', type=int, default=300)
    bc = sub.add_parser('unreal-batch-create')
    bc.add_argument('source')
    bc.add_argument('job_ids', nargs='+')
    bc.add_argument('--destination', default='')
    br = sub.add_parser('unreal-batch-run')
    br.add_argument('batch')
    br.add_argument('--engine', dest='engine_root', required=True)
    br.add_argument('--host-project', required=True)
    br.add_argument('--worker-timeout', type=int, default=300)
    br.add_argument('--max-jobs', type=int, default=64)
    br.add_argument('--retry-errors', action='store_true')
    bi = sub.add_parser('unreal-batch-inspect')
    bi.add_argument('batch')
    be = sub.add_parser('unreal-batch-export')
    be.add_argument('batch')
    be.add_argument('destination')
    for proposal in (candidate, un):
        proposal.add_argument('--transformation-file', default='')
    mr = sub.add_parser('memory-record')
    mr.add_argument('experiment')
    mr.add_argument('variant')
    mr.add_argument('--transformation-file', default='')
    ms = sub.add_parser('memory-search')
    ms.add_argument('--query', default='')
    ms.add_argument('--strategy', default='')
    ms.add_argument('--limit', type=int, default=5)
    ms.add_argument('--context-file', default='')
    me = sub.add_parser('memory-export')
    me.add_argument('destination')
    me.add_argument('--outcomes', nargs='+')
    parsed = parser.parse_args(argv)
    if parsed.command in ('list-operations', 'describe-operation', 'invoke'):
        try:
            return run_catalogue_command(parsed)
        except (CyToolError, OSError, ValueError) as error:
            failure = error if isinstance(error, CyToolError) else CyToolError('InvalidParameters', str(error))
            print_json({'error': failure.to_dict()}, stream=sys.stderr)
            return 1
    args = vars(parsed)
    command = args.pop("command")
    connect = args.pop("connect")
    data_dir = args.pop("data_dir")
    memory_dir = args.pop('memory_dir')
    function_index_dir = args.pop('function_index_dir')
    args = {k.replace("-", "_"): v for k, v in args.items() if v is not None}
    if 'sources' in args:
        args['sources'] = [str(Path(f).resolve()) for f in args['sources']]
    # CLI paths are resolved before the application's automatic private imports.
    for key in (
        "project",
        "source",
        "experiment",
        "destination",
        "capture",
        "engine_root",
        "host_project",
        "batch",
        "scene",
        "package",
        "game_executable",
        "suite",
        "campaign",
        "apk",
        "baseline_apk",
        "candidate_apk",
    ):
        if key in args and args[key]:
            args[key] = str(Path(args[key]).resolve())
    command = command.replace('-', '_')
    if command == 'unreal_capture_set':
        plan = json.loads(Path(args.pop('selection_file')).read_text(encoding='utf-8-sig'))
        if plan.get('schemaVersion') != 1:
            raise ValueError('Expected an Unreal selection v1')
        args['selections'] = plan['selections']
    if command == 'unreal_scene_capture':
        args['plan'] = json.loads(Path(args.pop('plan_file')).read_text(encoding='utf-8-sig'))
    plan_file = args.pop('android_scene_plan_file', None)
    if plan_file:
        from .unreal_android_scene_plan import load as load_android_plan

        args['scene_plan'] = load_android_plan(plan_file)
    compute_file = args.pop('compute_plan_file', None)
    if compute_file:
        from .unreal_compute_plan import load_any as load_compute_plan

        args['compute_plan'] = load_compute_plan(compute_file)
    if command == 'unreal_scene_suite_create':
        from .unreal_scene_suite import items_from_file

        args['items'] = items_from_file(args.pop('items_file'))
    if command == 'unreal_android_campaign_create':
        from .unreal_android_campaign import items_from_file

        args['items'] = items_from_file(args.pop('items_file'))
    for key, target in [
        ('transformation_file', 'transformation'),
        ('context_file', 'context'),
        ('contract_file', 'contract'),
        ('domains_file', 'domains'),
        ('material_inputs_file', 'material_inputs'),
        ('material_texture_inputs_file', 'material_texture_inputs'),
    ]:
        file = args.pop(key, None)
        if file:
            args[target] = json.loads(Path(file).read_text(encoding='utf-8-sig'))
    if command == 'unreal_propose':
        args['code'] = Path(args.pop('source')).read_text(encoding='utf-8-sig')
    if connect:
        try:
            def call(method, **kwargs):
                return call_remote(connect, method, **kwargs)
            job = run_job(call, command, args)
            return print_job(job)
        except (CyToolError, OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 1
    with create_runtime(data_dir, memory_dir=memory_dir, function_index_dir=function_index_dir) as runtime:
        actor = local_actor(runtime)
        session = runtime.create_session(actor, temporary=False)["sessionId"]
        job = runtime.submit(actor, session, command, args)
        try:
            while job["state"] not in ("Completed", "Failed", "Cancelled"):
                time.sleep(0.1)
                job = runtime.get_job(actor, job["jobId"])
        except KeyboardInterrupt:
            runtime.cancel(actor, job["jobId"])
            while job["state"] not in ("Completed", "Failed", "Cancelled"):
                time.sleep(0.1)
                job = runtime.get_job(actor, job["jobId"])
        return print_job(job)


def print_job(job):
    if job["state"] == "Completed":
        print_json(job["outputs"])
        return 0
    problem = {"state": job["state"], "error": job.get("error"), "workspace": job.get("workspace")}
    print_json(problem)
    print_json(problem, stream=sys.stderr)
    return 1


def run_catalogue_command(args):
    if args.connect:
        if args.command == 'list-operations':
            value = call_remote(args.connect, 'ListOperations')
        elif args.command == 'describe-operation':
            value = call_remote(args.connect, 'DescribeOperation', operationId=args.operation)
        else:
            value = remote_request(args.connect, {
                'method': 'invoke', 'name': args.operation, 'arguments': params(args),
            })
    else:
        with create_runtime(args.data_dir, memory_dir=args.memory_dir, function_index_dir=args.function_index_dir) as runtime:
            if args.command == 'list-operations':
                value = runtime.descriptor['operations']
            elif args.command == 'describe-operation':
                value = runtime.operation(args.operation)
            else:
                value = runtime.native().invoke(local_actor(runtime), args.operation, params(args))
    print_json(value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
