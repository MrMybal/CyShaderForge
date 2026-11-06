import argparse
import json
from pathlib import Path
import sys
import time
from .project import ROOT
from .tool import create_runtime
from .strategies import STRATEGIES
from .identity import local_actor

def main(argv=None):
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(prog="cysf",description="CyShaderForge — measured HLSL GPU experiments")
    parser.add_argument("--data-dir",type=Path,default=ROOT/"data/jobs")
    parser.add_argument('--memory-dir',type=Path,default=None,help='Persistent transformation memory (default CYSF_MEMORY_DIR or data/transformation-memory)')
    sub=parser.add_subparsers(dest="command",required=True)
    devices=sub.add_parser("devices"); devices.add_argument("--backend",choices=["d3d12","vulkan"],default="d3d12")
    caps=sub.add_parser('capabilities'); caps.add_argument('--backend',choices=['d3d12','vulkan'],default='d3d12'); caps.add_argument('--adapter',type=int,default=0)
    run=sub.add_parser("run"); run.add_argument("project"); run.add_argument("--conditions",default="Unspecified load/power/thermal conditions")
    compile=sub.add_parser('compile'); compile.add_argument('project'); compile.add_argument('--destination',default='')
    candidate=sub.add_parser("candidate"); candidate.add_argument("experiment"); candidate.add_argument("source"); candidate.add_argument("--parent",default="")
    search=sub.add_parser("optimize"); search.add_argument("experiment"); search.add_argument("--parent",default=""); search.add_argument("--iterations",type=int,default=3)
    search.add_argument("--strategies",nargs="+",choices=list(STRATEGIES)); search.add_argument("--url",default=""); search.add_argument("--model",default=""); search.add_argument("--llm-timeout",type=int,default=120)
    prepare=sub.add_parser("prepare"); prepare.add_argument("experiment"); prepare.add_argument("--parent",default=""); prepare.add_argument("--strategy",choices=list(STRATEGIES),default="loop_unroll")
    for name in ("inspect","select","export"):
        p=sub.add_parser(name); p.add_argument("experiment")
        if name=="select": p.add_argument("variant")
        if name=="export": p.add_argument("destination"); p.add_argument("--variant",default="")
    for p in (compile,run,candidate,search):
        p.add_argument("--backend",choices=["auto","d3d12","vulkan"],default="auto")
        p.add_argument("--adapter",type=int,default=0); p.add_argument("--worker-timeout",type=int,default=60); p.add_argument("--debug",action="store_true")
    ui=sub.add_parser('unreal-import'); ui.add_argument('capture'); ui.add_argument('--destination',default='')
    up=sub.add_parser('unreal-prepare'); up.add_argument('experiment'); up.add_argument('--parent',default=''); up.add_argument('--strategy',choices=list(STRATEGIES),default='redundant_math'); up.add_argument('--scene',default='')
    un=sub.add_parser('unreal-propose'); un.add_argument('experiment'); un.add_argument('source'); un.add_argument('--parent',default=''); un.add_argument('--engine',dest='engine_root',required=True); un.add_argument('--host-project',required=True); un.add_argument('--worker-timeout',type=int,default=300)
    ux=sub.add_parser('unreal-export'); ux.add_argument('experiment'); ux.add_argument('destination')
    ur=sub.add_parser('unreal-inspect'); ur.add_argument('experiment')
    uc=sub.add_parser('unreal-capture'); uc.add_argument('kind',choices=['catalog','global','material','debug_dump','global_demo','material_demo','material_fixture','material_parameters_fixture','material_texture_fixture','material_mips_fixture','material_trilinear_fixture','material_array_fixture']); uc.add_argument('--engine',dest='engine_root',required=True); uc.add_argument('--host-project',required=True); uc.add_argument('--destination',default=''); uc.add_argument('--worker-timeout',type=int,default=300); uc.add_argument('--backend',choices=['d3d12','vulkan'],default='d3d12'); uc.add_argument('--adapter',type=int,default=0)
    uc.add_argument('--material-inputs-file',default='',help='Controlled linear emissive input suite v1 JSON; material_parameters_fixture only')
    uc.add_argument('--material-texture-inputs-file',default='',help='Controlled texture Material input suite v1 JSON; point, bilinear or trilinear Material fixtures')
    for option in ('shader-type','material','source','shader-format','stage','entry','family','shader-pipeline'): uc.add_argument('--'+option)
    uc.add_argument('--permutation',type=int,default=0)
    uc.add_argument('--vertex-factory')
    uc.add_argument('--feature-level',choices=['sm5','sm6'],default='sm6')
    cs=sub.add_parser('unreal-capture-set'); cs.add_argument('selection_file'); cs.add_argument('--engine',dest='engine_root',required=True)
    cs.add_argument('--host-project',required=True); cs.add_argument('--destination',default=''); cs.add_argument('--worker-timeout',type=int,default=300)
    us=sub.add_parser('unreal-stage'); us.add_argument('experiment'); us.add_argument('variant'); us.add_argument('destination'); us.add_argument('--validation-id',default='')
    oi=sub.add_parser('unreal-override-install'); oi.add_argument('package'); oi.add_argument('--engine',dest='engine_root',required=True); oi.add_argument('--host-project',required=True); oi.add_argument('--worker-timeout',type=int,default=300)
    ore=sub.add_parser('unreal-override-rollback'); ore.add_argument('--host-project',required=True); ore.add_argument('--transaction',required=True)
    cook=sub.add_parser('unreal-cook'); cook.add_argument('maps',nargs='+'); cook.add_argument('--destination',default='')
    cook.add_argument('--engine',dest='engine_root',required=True); cook.add_argument('--host-project',required=True)
    cook.add_argument('--capture-filter',default=''); cook.add_argument('--required-contexts',nargs='*',default=[]); cook.add_argument('--worker-timeout',type=int,default=1800)
    game=sub.add_parser('unreal-runtime-run'); game.add_argument('game_executable'); game.add_argument('--project',default=''); game.add_argument('--destination',default='')
    game.add_argument('--backend',choices=['d3d12','vulkan'],default='d3d12'); game.add_argument('--adapter',type=int,default=0)
    game.add_argument('--expected-output-hash',default=''); game.add_argument('--allow-uncooked',dest='require_cooked',action='store_false'); game.add_argument('--worker-timeout',type=int,default=300)
    uw=sub.add_parser('unreal-workloads'); uw.add_argument('--experiment',default='')
    uv=sub.add_parser('unreal-validate'); uv.add_argument('experiment'); uv.add_argument('--variant',default='')
    uv.add_argument('--engine',dest='engine_root',required=True); uv.add_argument('--host-project',required=True)
    uv.add_argument('--backend',choices=['d3d12','vulkan'],default='d3d12'); uv.add_argument('--adapter',type=int,default=0); uv.add_argument('--worker-timeout',type=int,default=300)
    uv.add_argument('--workload',choices=['auto','controlled_global_v1','controlled_runtime_global_v1','controlled_vertex_v1','controlled_pixel_v1','controlled_material_v1','controlled_material_parameters_v1','controlled_material_texture_v1','controlled_material_mips_v1','controlled_material_trilinear_v1','controlled_material_array_v1'],default='auto')
    sf=sub.add_parser('unreal-scene-fixture'); sf.add_argument('--destination',default=''); sf.add_argument('--kind',choices=['surface','lit','post_process'],default='surface')
    sc=sub.add_parser('unreal-scene-capture'); sc.add_argument('plan_file'); sc.add_argument('--destination',default='')
    si=sub.add_parser('unreal-scene-inspect'); si.add_argument('scene')
    se=sub.add_parser('unreal-scene-export'); se.add_argument('scene'); se.add_argument('destination')
    sv=sub.add_parser('unreal-scene-validate'); sv.add_argument('experiment'); sv.add_argument('--variant',default=''); sv.add_argument('--probe-variant',required=True); sv.add_argument('--scene',required=True)
    for scene_command in (sf,sc,sv):
        scene_command.add_argument('--engine',dest='engine_root',required=True); scene_command.add_argument('--host-project',required=True)
        scene_command.add_argument('--backend',choices=['d3d12','vulkan'],default='d3d12'); scene_command.add_argument('--adapter',type=int,default=0)
        scene_command.add_argument('--worker-timeout',type=int,default=300)
    uj=sub.add_parser('unreal-jobs'); uj.add_argument('source'); uj.add_argument('--query',default=''); uj.add_argument('--limit',type=int,default=100); uj.add_argument('--offset',type=int,default=0); uj.add_argument('--permutation',type=int)
    for option in ('family','stage','shader-type','vertex-factory'): uj.add_argument('--'+option,default='')
    bc=sub.add_parser('unreal-batch-create'); bc.add_argument('source'); bc.add_argument('job_ids',nargs='+'); bc.add_argument('--destination',default='')
    br=sub.add_parser('unreal-batch-run'); br.add_argument('batch'); br.add_argument('--engine',dest='engine_root',required=True); br.add_argument('--host-project',required=True); br.add_argument('--worker-timeout',type=int,default=300); br.add_argument('--max-jobs',type=int,default=64); br.add_argument('--retry-errors',action='store_true')
    bi=sub.add_parser('unreal-batch-inspect'); bi.add_argument('batch')
    be=sub.add_parser('unreal-batch-export'); be.add_argument('batch'); be.add_argument('destination')
    for proposal in (candidate,un): proposal.add_argument('--transformation-file',default='')
    mr=sub.add_parser('memory-record'); mr.add_argument('experiment'); mr.add_argument('variant'); mr.add_argument('--transformation-file',default='')
    ms=sub.add_parser('memory-search'); ms.add_argument('--query',default=''); ms.add_argument('--strategy',default=''); ms.add_argument('--limit',type=int,default=5); ms.add_argument('--context-file',default='')
    me=sub.add_parser('memory-export'); me.add_argument('destination'); me.add_argument('--outcomes',nargs='+')
    args=vars(parser.parse_args(argv)); command=args.pop("command"); data_dir=args.pop("data_dir"); memory_dir=args.pop('memory_dir')
    args={k.replace("-","_"):v for k,v in args.items() if v is not None}
    # CLI paths are resolved before CyToolsCore's automatic private imports.
    for key in ("project","source","experiment","destination","capture","engine_root","host_project","batch","scene","package","game_executable"):
        if key in args and args[key]: args[key]=str(Path(args[key]).resolve())
    command=command.replace('-','_')
    if command=='unreal_capture_set':
        plan=json.loads(Path(args.pop('selection_file')).read_text(encoding='utf-8-sig'))
        if plan.get('schemaVersion')!=1: raise ValueError('Expected an Unreal selection v1')
        args['selections']=plan['selections']
    if command=='unreal_scene_capture': args['plan']=json.loads(Path(args.pop('plan_file')).read_text(encoding='utf-8-sig'))
    for key,target in [('transformation_file','transformation'),('context_file','context'),('material_inputs_file','material_inputs'),('material_texture_inputs_file','material_texture_inputs')]:
        file=args.pop(key,None)
        if file: args[target]=json.loads(Path(file).read_text(encoding='utf-8-sig'))
    if command=='unreal_propose': args['code']=Path(args.pop('source')).read_text(encoding='utf-8-sig')
    with create_runtime(data_dir,memory_dir=memory_dir) as runtime:
        actor=local_actor(runtime)
        session=runtime.create_session(actor,temporary=False)["sessionId"]
        job=runtime.submit(actor,session,command,args)
        try:
            while job["state"] not in ("Completed","Failed","Cancelled"):
                time.sleep(.1)
                job=runtime.get_job(actor,job["jobId"])
        except KeyboardInterrupt:
            runtime.cancel(actor,job["jobId"])
            while job["state"] not in ("Completed","Failed","Cancelled"):
                time.sleep(.1)
                job=runtime.get_job(actor,job["jobId"])
        print(json.dumps(job.get("outputs") if job["state"]=="Completed" else {"state":job["state"],"error":job.get("error"),"workspace":job.get("workspace")},indent=2,ensure_ascii=False))
        return 0 if job["state"]=="Completed" else 1

if __name__=="__main__": raise SystemExit(main())
