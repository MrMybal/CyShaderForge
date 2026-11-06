"""Thin CyUI frontend over the same CyToolsCore jobs used by MCP and the CLI."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import traceback
from imgui_bundle import imgui as i, hello_imgui as h
import cyui as c
from cyui_modules.diff import DiffDocument, DiffState, diff_viewer
from cyshaderforge.project import ROOT, load_project, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge.identity import local_actor
from cyshaderforge.history import History, VALID
from cyshaderforge.experiment import report
from cyshaderforge.strategies import STRATEGIES
from cyshaderforge.pipeline import graphics,compile_only,validate_pipeline
from cyshaderforge.resources import validate_resource

TRANSLATIONS={
 "Project":"Projet","Variants":"Variantes","Agent / MCP":"Agent / MCP","Options":"Options", "Open project":"Ouvrir le projet",
 "Project file":"Fichier du projet","New demo project":"Nouveau projet de démonstration","New project directory":"Dossier du nouveau projet",
 "Save source and tests":"Enregistrer le shader et les tests","Run reference":"Exécuter la référence","Stop":"Arrêter",
 "Experiment directory":"Dossier de l’expérience","Open experiment":"Ouvrir l’expérience","Shader source":"Code du shader",
 "Test cases":"Cas de test","Count":"Éléments","Absolute tolerance":"Tolérance absolue","Relative tolerance":"Tolérance relative",
 "Conditions":"Conditions de mesure","Adapter index":"Indice du GPU","Test settings":"Réglages du test",
 "Select as parent":"Choisir comme parent","Export directory":"Dossier d’export","Export selected":"Exporter la sélection",
 "Source comparison":"Comparaison des sources","Validation / measurements":"Validation / mesures","Refresh":"Actualiser",
 "No experiment":"Aucune expérience","Run a reference or open a saved experiment.":"Exécutez une référence ou ouvrez une expérience enregistrée.",
 "Strategy":"Stratégie","Prepare context":"Préparer le contexte","Copy context":"Copier le contexte","Submit proposal":"Soumettre la proposition",
 "Complete candidate HLSL":"Code HLSL complet de la variante","Provider":"Fournisseur","Model":"Modèle","Changes":"Modifications",
 "Language":"Langue","Theme":"Thème","Text size":"Taille du texte","Save preferences":"Enregistrer les préférences",
 "Configuration file":"Fichier de configuration","Save configuration":"Enregistrer la configuration","Load configuration":"Charger la configuration",
 "Autosave configuration":"Enregistrer la configuration au lancement","Licenses":"Licences","Ready":"Prêt","Job":"Tâche",
 "Use CyToolsCore MCP/SDK to request context, propose a transformation and inspect the result. No model is required in this application.":"Utilisez le MCP/SDK CyToolsCore pour demander le contexte, proposer une transformation et consulter son résultat. Aucun modèle n’est requis dans l’application.",
 "The selected variant is correct only on the listed test cases. Performance belongs to this hardware configuration.":"La variante est correcte sur les seuls tests indiqués. Les performances concernent cette configuration matérielle.",
 "Save the project before measuring edited source or tests.":"Enregistrez le projet avant de mesurer le code ou les tests modifiés.",
 "Include dependencies and resources":"Dépendances et ressources","Logs":"Journal","Copy logs":"Copier le journal",
 "Constants (JSON)":"Constantes (JSON)","Apply constants":"Appliquer les constantes","Input file":"Fichier d’entrée","Expected file":"Fichier de référence",
 "Backend":"Backend","Discover GPUs":"Détecter les GPU",
 "Save the backend choice before running a new experiment.":"Enregistrez le choix du backend avant de lancer une nouvelle expérience."
 ,"Example project":"Projet d’exemple","Compile only":"Compiler uniquement","Advanced project JSON":"Configuration JSON avancée",
 "Apply project JSON":"Appliquer la configuration JSON","Compilation does not validate outputs or measure a gain.":"Compiler ne valide pas les sorties et ne mesure aucun gain.",
 "Shader stage":"Étape du shader","Compilation result":"Résultat de compilation","No execution tests in this compile-only project.":"Ce projet de compilation ne contient aucun test d’exécution.",
 "Coverage":"Prise en charge","Refresh capabilities":"Actualiser les capacités",
 "Stage":"Étape","Compile":"Compiler","Execute":"Exécuter","Validate":"Valider","Benchmark":"Mesurer","Yes":"Oui","No":"Non"
}

EXAMPLES=[('Compute: scalar buffers','app/demo/{scalar}'),('Compute: structures','app/demo/resources/structured/project.{backend}.cysf.json'),
                      ('Compute : tableaux de buffers','app/demo/advanced/descriptor-buffers/project.{backend}.cysf.json'),
                      ('Compute : tableaux de textures','app/demo/advanced/descriptor-textures/project.{backend}.cysf.json'),
                      ('Compute : trois passes buffer','app/demo/advanced/sequence-buffer/project.{backend}.cysf.json'),
                      ('Compute : trois passes texture','app/demo/advanced/sequence-texture/project.{backend}.cysf.json'),
                      ('Ray tracing inline : triangles','app/demo/advanced/ray-query/project.{backend}.cysf.json'),
                        *[(f'Ray tracing : {name}',f'app/demo/ray-scenes/{name}/project.{{backend}}.cysf.json') for name in ('indexed-uint16','indexed-uint32','multi-record','record-data')],
                        *[(f'Ray tracing : {stage}',f'app/demo/ray-pipelines/{stage}/project.{{backend}}.cysf.json') for stage in ('raygeneration','miss','closesthit','anyhit','callable','intersection')],
                      ('Compute: textures + sampler','app/demo/resources/sampler/project.{backend}.cysf.json'),('Raster: pixel','app/demo/graphics/pixel/project.{backend}.cysf.json'),
                      ('Raster: vertex','app/demo/graphics/vertex/project.{backend}.cysf.json'),('Raster: geometry','app/demo/graphics/geometry/project.{backend}.cysf.json'),
                      ('Raster: hull','app/demo/graphics/hull/project.{backend}.cysf.json'),('Raster: domain','app/demo/graphics/domain/project.{backend}.cysf.json'),
                      ('Raster: textures','app/demo/graphics/textured/project.{backend}.cysf.json'),('Raster: indexed','app/demo/graphics/indexed/project.{backend}.cysf.json'),
                      ('Raster: 8 cibles MRT','app/demo/graphics/mrt/project.{backend}.cysf.json'),('Raster: blending MRT','app/demo/graphics/mrt-blend/project.{backend}.cysf.json'),
                      ('Raster: profondeur','app/demo/graphics/depth-export/project.{backend}.cysf.json'),('Raster: stencil','app/demo/graphics/stencil/project.{backend}.cysf.json'),
                      ('Raster: MSAA 4x','app/demo/graphics/msaa-depth/project.{backend}.cysf.json'),
                      ('Mesh : triangle','app/demo/mesh/mesh/project.{backend}.cysf.json'),('Mesh : grille 3D','app/demo/mesh/mesh-grid/project.{backend}.cysf.json'),
                      ('Amplification : payload','app/demo/mesh/amplification/project.{backend}.cysf.json'),('Amplification : grille','app/demo/mesh/amplification-grid/project.{backend}.cysf.json'),
                      ('Mesh : attributs primitifs','app/demo/mesh/mesh-primitive/project.{backend}.cysf.json'),
                      ('Compile: mesh','app/demo/compile/mesh/project.{backend}.cysf.json'),('Compile: amplification','app/demo/compile/amplification/project.{backend}.cysf.json'),('Compile: ray library','app/demo/compile/ray-library/project.{backend}.cysf.json')]

def example_path(pattern,backend):
    return ROOT/pattern.format(backend=backend,scalar="project.vulkan.cysf.json" if backend=="vulkan" else "project.cysf.json")

def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--smoke-test",action="store_true"); parser.add_argument("--theme",default=None)
    parser.add_argument("--lang",default=None); parser.add_argument("--experiment",default="")
    parser.add_argument("--capture",default=""); parser.add_argument("--tab",type=int,default=0)
    parser.add_argument("--variant-index",type=int,default=0)
    parser.add_argument('--unreal-experiment',default='')
    parser.add_argument('--unreal-scene',default='')
    parser.add_argument('--unreal-scene-plan',default='')
    parser.add_argument('--unreal-engine',default=os.getenv('CYSF_UE_ENGINE','C:/UnrealEngine/UE_5.5'))
    parser.add_argument('--unreal-host',default=str(ROOT/'integrations/unreal/Host/ShaderForgeHost.uproject'))
    parser.add_argument('--unreal-input-id',default='',help='Initially filter Unreal parameterized Material results by input ID')
    parser.add_argument('--unreal-show-inputs',action='store_true',help='Initially expand the immutable Unreal material inputs and dependencies')
    parser.add_argument('--memory-dir',default=None)
    parser.add_argument('--unreal-batch',default='')
    parser.add_argument('--data-dir',type=Path,default=ROOT/'data/jobs')
    parser.add_argument("--project",default=str(ROOT/"app/demo/project.cysf.json"))
    args=parser.parse_args(argv)
    settings=ROOT/"data/settings/desktop.json"
    prefs=json.loads(settings.read_text()) if settings.exists() else {}
    state={"project_file":args.project,"new_dir":str(ROOT/"data/projects/MyShader"),"experiment":args.experiment,
           "project":None,"code":"","report":None,"variant_index":max(0,args.variant_index),"case_index":0,"adapter":0,
           "conditions":"Desktop UI active; clocks/power not locked; other GPU workloads and ambient temperature unrecorded",
           "error":"","job":None,"completed":"","log":"","proposal":"","provider":"external-mcp-sdk","model":"unspecified","changes":"",
           "prompt":"","strategy":5,"export":str(ROOT/"data/exports/selected"),"config_file":str(ROOT/"data/settings/generation.json"),
           "autosave":False,"frame":0,"constants_text":"","adapters":[],"example":0,"project_json":"","compilation":"","capabilities":None,"theme":args.theme or prefs.get("theme","mid-grey"),"lang":args.lang or prefs.get("lang","en"),"font":prefs.get("font",17.)}
    diff=DiffDocument(); diff_state=DiffState(); diff_key=None
    state.update(unreal_capture='',unreal_experiment=args.unreal_experiment,unreal_report=None,unreal_variant=max(0,args.variant_index),
        unreal_engine=args.unreal_engine,unreal_host=args.unreal_host,
        unreal_export=str(ROOT/'data/exports/unreal-selected'),unreal_code='',unreal_prompt='',unreal_catalog='',unreal_types=[],unreal_filter='',
        unreal_shader_type='FCysfSmokeCS',unreal_material='/Game/CysfDemo/M_Controlled',unreal_material_index='',unreal_permutation=0,unreal_vf='',unreal_material_inputs_file='',unreal_texture_inputs_file='',
        unreal_shader_format='',unreal_selections=[],unreal_input_id=args.unreal_input_id,
        unreal_scene=args.unreal_scene,unreal_scene_plan=args.unreal_scene_plan,unreal_scene_probe='',unreal_scene_kind=0)
    from cyshaderforge.memory import TransformationMemory
    memory=TransformationMemory(args.memory_dir)
    state.update(memory_query='',memory_result=memory.search(limit=50),memory_selected=0,
        memory_export=str(ROOT/'data/exports/transformation-dataset'),transformation_file='')
    state.update(unreal_backend=0,unreal_feature_level=1,unreal_adapter=0,unreal_jobs_query='',unreal_jobs_result=None,unreal_job_ids=set(),
        unreal_batch=args.unreal_batch,unreal_batch_result=None,unreal_batch_max=8,unreal_batch_retry=False,
        unreal_batch_export=str(ROOT/'data/exports/unreal-batch'))
    c.register_translations("fr",TRANSLATIONS); c.set_locale(state["lang"])
    label=c.tr_label
    runner=h.RunnerParams(); runner.app_window_params.window_title="CyShaderForge"
    runner.app_window_params.window_geometry.size=(1280,900)
    runner.ini_filename=str(ROOT/"data/settings/imgui.ini")
    runner.app_window_params.restore_previous_geometry=False
    if hasattr(runner.fps_idling,"fps_idle"): runner.fps_idling.fps_idle=4

    def load():
        state["project"]=load_project(Path(state["project_file"]))
        state["saved_backend"]=state["project"]["backend"]; state["adapters"]=[]
        state["case_index"]=0
        state["example"]=next((index for index,(_,file) in enumerate(EXAMPLES) if example_path(file,state["project"]["backend"]).resolve()==Path(state["project_file"]).resolve()),0)
        state["constants_text"]=json.dumps(state["project"]["tests"][0]["constants"]) if state['project']['tests'] else '[]'
        state['project_json']=json.dumps(state['project'],indent=2,ensure_ascii=False)
        state["code"]=(Path(state["project_file"]).parent/state["project"]["source"]["file"]).read_text(encoding="utf-8-sig")
    def refresh():
        state["report"]=report(Path(state["experiment"])); state["variant_index"]=min(state["variant_index"],len(state["report"]["variants"])-1)
    def config():
        return {"schemaVersion":1,"project":state["project_file"],"adapter":state["adapter"],"conditions":state["conditions"],"strategy":list(STRATEGIES)[state["strategy"]]}
    def save_config(): write_json(Path(state["config_file"]),config())
    def field(key,title):
        _,state[key]=i.input_text(label(title),state[key])
    def safe(action):
        try: action(); state["error"]=""
        except Exception as exc: state["error"]=str(exc); state["log"]+=traceback.format_exc()+"\n"
    # HelloImGui rebuilds its font atlas after PostInit. Keep CyUI's font handles
    # in that atlas by using the dedicated font callback, never PostInit.
    runner.callbacks.setup_imgui_style=lambda:c.apply(state["theme"],"compact")
    runner.callbacks.load_additional_fonts=lambda:c.load_fonts(size=state["font"])
    load()
    if state["experiment"]: safe(refresh)
    if args.unreal_experiment:
        from cyshaderforge import unreal
        def load_unreal():
            value=unreal.report(args.unreal_experiment); state['unreal_report']=value
            state['unreal_backend']=int('VULKAN' in value['capture']['selection']['shader_format'])
            state['unreal_feature_level']=int('SM5' not in value['capture']['selection']['shader_format'])
            records=value['variants'][min(state['unreal_variant'],len(value['variants'])-1)]['result'].get('host_validations',[])
            if records: state['unreal_adapter']=records[-1].get('requested_adapter',0)
        safe(load_unreal)
    if args.unreal_batch:
        from cyshaderforge.unreal_jobs import inspect as inspect_batch
        safe(lambda:state.update(unreal_batch_result=inspect_batch(args.unreal_batch)))
    with create_runtime(args.data_dir,memory_dir=memory.root) as runtime:
        actor=local_actor(runtime); session=runtime.create_session(actor,temporary=False)["sessionId"]
        def submit(op,params):
            if op in ('candidate','propose','unreal_propose') and state['transformation_file']:
                params['transformation']=json.loads(Path(state['transformation_file']).read_text(encoding='utf-8-sig'))
            if state["autosave"]: save_config()
            state["job"]=runtime.submit(actor,session,op,params); state["error"]=""
            state["log"]+=f"{op}: {state['job']['jobId']}\n"
        def gpu(): return {"adapter":state["adapter"],"backend":"auto"}
        def draw_project(active):
            nonlocal diff_key
            i.begin_disabled(active)
            examples=EXAMPLES
            changed,state['example']=i.combo(label('Example project'),state['example'],[x[0] for x in examples])
            if changed:
                def example():
                    state['project_file']=str(example_path(examples[state['example']][1],state['project']['backend'])); load()
                safe(example)
            field("project_file","Project file"); i.same_line()
            if c.button(label("Open project")): safe(load)
            field("new_dir","New project directory"); i.same_line()
            if c.button(label("New demo project")):
                def create():
                    shutil.copytree(ROOT/"app/demo",Path(state["new_dir"]))
                    state["project_file"]=str(Path(state["new_dir"])/"project.cysf.json"); load()
                safe(create)
            if c.begin_properties("execution"):
                c.property(c.tr("Backend")); changed,index=i.combo("##backend",("d3d12","vulkan").index(state["project"]["backend"]),["DirectX 12","Vulkan 1.2 / SPIR-V"])
                if changed: state["project"]["backend"]=("d3d12","vulkan")[index]; state["adapters"]=[]
                c.property(c.tr("Adapter index")); _,state["adapter"]=i.input_int("##adapter",state["adapter"]); state["adapter"]=max(0,state["adapter"])
                c.property(c.tr("Conditions")); _,state["conditions"]=i.input_text("##conditions",state["conditions"])
                c.end_properties()
            if c.button(label("Discover GPUs")): safe(lambda:submit("devices",{"backend":state["project"]["backend"]}))
            for adapter in state["adapters"]:
                i.text_unformatted(f"{adapter['index']}: {adapter['name']} | {adapter.get('device_type','')} | {adapter['driver_version']}")
            backend_changed=state["saved_backend"]!=state["project"]["backend"]
            if backend_changed: c.callout("warning",c.tr("Save the backend choice before running a new experiment."))
            c.text_dim(c.tr('Shader stage')+': '+state['project']['source']['profile']+(' / raster pipeline' if graphics(state['project']) else ''))
            mesh_groups=state['project'].get('pipeline',{}).get('draw',{}).get('mesh_groups')
            if mesh_groups is not None:
                c.text_dim('Mesh / amplification | groupes API : '+str(mesh_groups))
                c.text_faint('Groupes, ressources et étapes liées : configuration JSON avancée.')
            i.begin_disabled(backend_changed)
            if c.button(label('Compile only')): safe(lambda:submit('compile',{'project':str(Path(state['project_file']).resolve()),**gpu()}))
            i.end_disabled()
            c.text_faint(c.tr('Compilation does not validate outputs or measure a gain.'))
            i.begin_disabled(backend_changed or compile_only(state['project']))
            if c.primary_button(label("Run reference")):
                safe(lambda:submit("run",{"project":str(Path(state["project_file"]).resolve()),"conditions":state["conditions"],**gpu()}))
            i.end_disabled()
            i.same_line()
            if c.button(label("Save source and tests")):
                def save():
                    root=Path(state["project_file"]).parent
                    import uuid
                    check_file=root/(".cysf-check-"+uuid.uuid4().hex+".json")
                    try:
                        write_json(check_file,state['project']); load_project(check_file)
                    finally:
                        check_file.unlink(missing_ok=True)
                    (root/state["project"]["source"]["file"]).write_text(state["code"],encoding="utf-8")
                    write_json(Path(state["project_file"]),state["project"]); load()
                safe(save)
            c.text_faint(c.tr("Save the project before measuring edited source or tests."))
            c.section_title(c.tr("Shader source"))
            _,state["code"]=i.input_text_multiline("##source",state["code"],c.dp2(-1,230))
            project=state["project"]
            if project.get('pipeline',{}).get('type')=='compute_sequence':
                i.text_wrapped(' → '.join(p['name'] for p in project['pipeline']['passes'])+' | source sélectionnée : '+project['pipeline']['selected_pass'])
            if project.get('pipeline',{}).get('type')=='raytracing':
                i.text_wrapped('Pipeline ray tracing | source : '+project['pipeline'].get('selected_shader',project['source']['stage'])+' / '+project['source']['stage']+' | '+', '.join(project['pipeline'].get('shaders',project['pipeline'].get('stages',{}))))
                if project['pipeline'].get('tables'):
                    t=project['pipeline']['tables']; i.text_wrapped(f"Shader tables : {len(t['hit'])} hit, {len(t['miss'])} miss, {len(t['callable'])} callable | constantes locales : {project['pipeline'].get('local_constants',{}).get('count',0)*4} octets")
            if not project['tests']: c.text_dim(c.tr('No execution tests in this compile-only project.'))
            if project['tests'] and c.begin_section(label("Test cases")):
                changed,state["case_index"]=i.combo("##case",state["case_index"],[v["id"] for v in project["tests"]])
                case=project["tests"][state["case_index"]]
                if changed: state["constants_text"]=json.dumps(case["constants"])
                i.text_unformatted(f"{case['id']}   count={case['count']}   constants={case['constants']}")
                if c.begin_properties("tests"):
                    c.property(c.tr("Count")); _,case["count"]=i.input_int("##count",case["count"])
                    c.property(c.tr("Constants (JSON)")); _,state["constants_text"]=i.input_text("##constants",state["constants_text"])
                    c.property(c.tr("Absolute tolerance")); _,project["comparison"]["absolute"]=i.input_double("##abs",project["comparison"]["absolute"])
                    c.property(c.tr("Relative tolerance")); _,project["comparison"]["relative"]=i.input_double("##rel",project["comparison"]["relative"])
                    c.property("Warmup"); _,project["benchmark"]["warmup"]=i.input_int("##warmup",project["benchmark"]["warmup"])
                    c.property("Repetitions"); _,project["benchmark"]["repetitions"]=i.input_int("##reps",project["benchmark"]["repetitions"])
                    c.end_properties()
                if c.button(label("Apply constants")):
                    def constants():
                        values=json.loads(state["constants_text"])
                        if not isinstance(values,list) or len(values)>32 or any(type(v) is not int or not 0<=v<=0xffffffff for v in values):
                            raise ValueError("Constants require an array of at most 32 uint32 values")
                        case["constants"]=values
                    safe(constants)
                for name,fixture in case["buffers"].items():
                    if "file" in fixture:
                        _,fixture["file"]=i.input_text(label("Input file")+" / "+name+"##input",fixture["file"])
                for name,file in case.get("expected",{}).items():
                    _,case["expected"][name]=i.input_text(label("Expected file")+" / "+name+"##expected",file)
                i.text_wrapped(json.dumps(case,ensure_ascii=False)); c.end_section()
            if c.begin_section(label("Include dependencies and resources"),False):
                i.text_wrapped(json.dumps({"source":project["source"],"resources":project["resources"],"constraints":project["constraints"]},indent=2,ensure_ascii=False)); c.end_section()
            if c.begin_section(label('Advanced project JSON'),False):
                _,state['project_json']=i.input_text_multiline('##project_json',state['project_json'],c.dp2(-1,340))
                if c.button(label('Apply project JSON')):
                    def apply_json():
                        from jsonschema import Draft202012Validator
                        p=json.loads(state['project_json']); version=p.get('schemaVersion')
                        schema=ROOT/'app/cyshaderforge/schemas'/('project-v2.schema.json' if version==2 else 'project.schema.json')
                        Draft202012Validator(json.loads(schema.read_text())).validate(p); validate_pipeline(p)
                        if version==2:
                            for r in p['resources']: validate_resource(r)
                        code=(Path(state['project_file']).parent/p['source']['file']).read_text(encoding='utf-8-sig')
                        state['project']=p; state['code']=code; state['case_index']=0
                        state['constants_text']=json.dumps(p['tests'][0]['constants']) if p['tests'] else '[]'
                    safe(apply_json)
                c.end_section()
            if state['compilation'] and c.begin_section(label('Compilation result'),False):
                i.text_wrapped(state['compilation']); c.end_section()
            i.end_disabled()

        def draw_variants(active):
            nonlocal diff_key
            field("experiment","Experiment directory"); i.same_line()
            if c.button(label("Open experiment")): safe(refresh)
            if not state["report"]:
                c.empty_state(c.tr("No experiment"),c.tr("Run a reference or open a saved experiment.")); return
            r=state["report"]; variants=r["variants"]
            c.text_dim(r["project"]["backend"]+" | "+r["environment"]["hardware"]["name"]+" | "+str(r["environment"]["hardware"]["driver_version"]))
            c.text_faint("Configuration: "+r["configuration_id"][:20])
            if i.begin_table("variants",4,i.TableFlags_.borders|i.TableFlags_.row_bg|i.TableFlags_.scroll_y,c.dp2(0,145)):
                for title in ("Variant","Parent","Status","Reason"): i.table_setup_column(title)
                i.table_headers_row()
                for index,v in enumerate(variants):
                    i.table_next_row(); i.table_set_column_index(0)
                    clicked,_=i.selectable(v["id"]+(" *" if v["id"]==r["selected"] else ""),index==state["variant_index"])
                    if clicked: state["variant_index"]=index
                    for col,value in enumerate((v["parent"] or "—",v["status"],v["reason"]),1): i.table_set_column_index(col); i.text_unformatted(value[:120])
                i.end_table()
            v=variants[state["variant_index"]]
            i.begin_disabled(active or v["status"] not in VALID)
            if c.button(label("Select as parent")): safe(lambda:submit("select",{"experiment":state["experiment"],"variant":v["id"]}))
            field("export","Export directory"); i.same_line()
            if c.primary_button(label("Export selected")): safe(lambda:submit("export",{"experiment":state["experiment"],"variant":v["id"],"destination":state["export"]}))
            i.end_disabled()
            if c.begin_section(label("Validation / measurements")):
                c.callout("warning" if v["status"]!="valid_improved" else "success",v["reason"])
                for case,b in v["result"].get("benchmarks",{}).items():
                    if b.get('binary_identical'): i.text_unformatted(f'{case}: binaires identiques ; gain exclu du classement')
                    elif 'speedup' in b and b['speedup'] is None: i.text_unformatted(f'{case}: timestamps sous la résolution mesurable ; gain indéterminé')
                    elif "speedup" in b: i.text_unformatted(f"{case}: {b['speedup']:.3f}x  gain={100*b['gain_fraction']:.2f}%  unstable={b['unstable']}")
                    elif b.get('under_resolution'): i.text_unformatted(f"{case}: median={b['median_us']:.3f} us ; sous la résolution mesurable")
                    else: i.text_unformatted(f"{case}: median={b['median_us']:.3f} us  CV={b['cv']:.3f}")
                    if b.get('rounds'):
                        reference=', '.join(f"{r['baseline']['median_us']:.3f}" for r in b['rounds'])
                        candidate=', '.join(f"{r['candidate']['median_us']:.3f}" for r in b['rounds'])
                        i.text_wrapped(f"Médianes GPU par tour (us) : référence [{reference}] ; variante [{candidate}] ; instable={b['unstable']}")
                c.text_dim(c.tr("The selected variant is correct only on the listed test cases. Performance belongs to this hardware configuration."))
                for case,check in v["result"].get("validation",{}).items():
                    if i.tree_node(f"{case}: {'PASS' if check['passed'] else 'FAIL'}"):
                        i.text_wrapped(json.dumps(check,indent=2,ensure_ascii=False)); i.tree_pop()
                c.end_section()
            if c.begin_section(label("Source comparison")):
                key=(state["experiment"],v["id"])
                if key!=diff_key:
                    with History(Path(state["experiment"]),writable=False) as history:
                        source=r["project"]["source"]["file"]
                        before=(history.source_dir(v["parent"] or r["baseline"])/source).read_text(encoding="utf-8")
                        after=(history.source_dir(v["id"])/source).read_text(encoding="utf-8")
                    diff.set_texts(before,after,"cpp"); diff_key=key
                diff_viewer("source_diff",diff_state,diff,c.dp2(0,280)); c.end_section()

        def draw_agent(active):
            c.callout("info",c.tr("Use CyToolsCore MCP/SDK to request context, propose a transformation and inspect the result. No model is required in this application."))
            field("experiment","Experiment directory")
            _,state["strategy"]=i.combo(label("Strategy"),state["strategy"],list(STRATEGIES))
            i.begin_disabled(active)
            if c.button(label("Prepare context")): safe(lambda:submit("prepare",{"experiment":state["experiment"],"strategy":list(STRATEGIES)[state["strategy"]]}))
            i.same_line()
            if c.button(label("Copy context")): i.set_clipboard_text(state["prompt"])
            field("provider","Provider"); field("model","Model"); field("changes","Changes")
            field('transformation_file','Recette JSON (optionnelle)')
            _,state["proposal"]=i.input_text_multiline(label("Complete candidate HLSL"),state["proposal"],c.dp2(-1,300))
            if c.primary_button(label("Submit proposal")):
                safe(lambda:submit("propose",{"experiment":state["experiment"],"code":state["proposal"],"provider":state["provider"],"model":state["model"],
                    "strategy":list(STRATEGIES)[state["strategy"]],"changes":state["changes"],**gpu()}))
            i.end_disabled()

        def draw_memory(active):
            c.callout('info','Mémoire locale : recettes, préconditions et preuves. Le score augmente avec les gains stables distincts ; les échecs comptent aussi. Une compilation seule ne prouve aucun gain.')
            c.text_dim(str(memory.root/'memory.json'))
            field('memory_query','Rechercher une transformation')
            i.begin_disabled(active)
            if c.button('Rechercher / actualiser'):
                safe(lambda:state.update(memory_result=memory.search(state['memory_query'],limit=50),memory_selected=0))
            i.end_disabled()
            matches=state['memory_result']['matches']
            if i.begin_table('memory_patterns',4,i.TableFlags_.borders|i.TableFlags_.row_bg):
                for title in ('Recette','Score / 100','Gains / échecs','Observations'): i.table_setup_column(title)
                i.table_headers_row()
                for index,row in enumerate(matches):
                    s=row['statistics']; i.table_next_row(); i.table_set_column_index(0)
                    clicked,_=i.selectable(row['definition']['title'],index==state['memory_selected'])
                    if clicked: state['memory_selected']=index
                    for col,value in enumerate((str(s['score']),f"{s['wins']} / {s['failures']}",str(s['observations'])),1):
                        i.table_set_column_index(col); c.text_dim(value)
                i.end_table()
            if matches:
                row=matches[min(state['memory_selected'],len(matches)-1)]
                c.heading(row['definition']['title'],2)
                i.text_wrapped(row['definition']['recipe'])
                for condition in row['definition']['preconditions']: i.text_wrapped('• '+condition)
                if i.begin_table('memory_configurations',5,i.TableFlags_.borders|i.TableFlags_.row_bg):
                    for title in ('GPU / Contexte','Backend','Pilote','Score / 100','Gains / échecs'): i.table_setup_column(title)
                    i.table_headers_row()
                    for config in row['configurations']:
                        ctx=config['context']; hardware=ctx.get('environment',{}).get('hardware',{}); s=config['statistics']
                        values=(hardware.get('name') or ctx['engine_version'],ctx['backend'],str(hardware.get('driver_version','Non mesuré')),
                            str(s['score']),f"{s['wins']} / {s['failures']}")
                        i.table_next_row()
                        for col,value in enumerate(values): i.table_set_column_index(col); c.text_dim(value)
                    i.end_table()
                if c.begin_section('Provenance et exemples',False):
                    i.input_text_multiline('##memory_details',json.dumps(row,indent=2,ensure_ascii=False),c.dp2(-1,220),i.InputTextFlags_.read_only)
                    c.end_section()
                if c.button('Copier la recette / preuves'): i.set_clipboard_text(json.dumps(row,indent=2,ensure_ascii=False))
            field('memory_export','Dossier du jeu de données')
            i.begin_disabled(active)
            if c.button('Exporter JSONL pour entraînement'):
                safe(lambda:submit('memory_export',{'destination':state['memory_export']}))
            i.end_disabled()

        def draw_unreal(active):
            nonlocal diff_key
            from cyshaderforge import unreal
            c.callout('info','Unreal : scènes D3D12 vérifiées sous UE 5.5 sur NVIDIA et AMD intégré. Plugin chargé et compilations Global vérifiées sous UE 5.6–5.8. Les autres scènes et plateformes exigent leurs propres validations ; aucun gain déduit de la compilation.')
            field('unreal_engine','Installation Unreal'); field('unreal_host','Projet hôte .uproject')
            _,state['unreal_backend']=i.combo('RHI Unreal',state['unreal_backend'],['D3D12','Vulkan'])
            if state['unreal_backend']==1:
                _,state['unreal_feature_level']=i.combo('Niveau Vulkan',state['unreal_feature_level'],['SM5','SM6'])
                c.callout('warning','Unreal / Vulkan : replay hôte non qualifié dans cette livraison ; les caches initiaux SM5 et SM6 ont atteint leurs délais. Les essais D3D12 et le backend Vulkan autonome ont des qualifications séparées.')
            _,state['unreal_adapter']=i.input_int('Adaptateur Unreal',state['unreal_adapter']); state['unreal_adapter']=max(0,state['unreal_adapter'])
            if c.begin_section('Scènes du projet',state['unreal_report'] is None):
                i.begin_disabled(active)
                _,state['unreal_scene_kind']=i.combo('Matériau de démonstration',state['unreal_scene_kind'],['Surface non éclairée','Surface éclairée','Post-traitement'])
                if c.button('Créer la scène de démonstration (matériau et Static Mesh)'):
                    safe(lambda:submit('unreal_scene_fixture',{'kind':['surface','lit','post_process'][state['unreal_scene_kind']],'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                        'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter']}))
                field('unreal_scene_plan','Plan de capture de scène (JSON)')
                if c.button('Capturer la scène du projet'):
                    safe(lambda:submit('unreal_scene_capture',{'plan':json.loads(Path(state['unreal_scene_plan']).read_text(encoding='utf-8-sig')),
                        'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                        'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter']}))
                i.end_disabled()
                if state['unreal_scene']: c.text_dim('Scène conservée : '+state['unreal_scene'])
                c.text_dim('La capture utilise la carte enregistrée sur disque. Les dépendances et les caméras sont conservées dans le paquet.')
                c.end_section()
            if c.begin_section('Captures et catalogue Unreal',state['unreal_report'] is None):
                i.begin_disabled(active)
                if c.button('Cataloguer les shaders'):
                    safe(lambda:submit('unreal_capture',{'kind':'catalog','engine_root':state['unreal_engine'],'host_project':state['unreal_host']}))
                field('unreal_shader_type','Type de shader Unreal')
                field('unreal_shader_format','Format cible explicite (optionnel)')
                target_format=state['unreal_shader_format'] or ('PCD3D_SM6' if state['unreal_backend']==0 else 'SF_VULKAN_'+['SM5','SM6'][state['unreal_feature_level']])
                c.text_dim('Capture Global sans GPU : '+target_format)
                field('unreal_vf','Vertex factory (optionnelle)')
                _,state['unreal_permutation']=i.input_int('Permutation Unreal',state['unreal_permutation']); state['unreal_permutation']=max(0,state['unreal_permutation'])
                if c.button('Capturer le Global Shader'):
                    safe(lambda:submit('unreal_capture',{'kind':'global','shader_type':state['unreal_shader_type'],'permutation':state['unreal_permutation'],
                        'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],'backend':['d3d12','vulkan'][state['unreal_backend']],
                        'feature_level':['sm5','sm6'][state['unreal_feature_level']] if state['unreal_backend']==1 else 'sm6','adapter':state['unreal_adapter'],'shader_format':target_format}))
                if c.button('Ajouter à la sélection ciblée'):
                    choice={'shader_type':state['unreal_shader_type'],'permutation':state['unreal_permutation'],'shader_format':target_format}
                    if choice not in state['unreal_selections'] and len(state['unreal_selections'])<64: state['unreal_selections'].append(choice)
                if state['unreal_selections']:
                    c.text_dim(f"{len(state['unreal_selections'])} sélections explicites (maximum 64)")
                    for choice in state['unreal_selections']: c.text_dim(f"{choice['shader_type']} / P{choice['permutation']} / {choice['shader_format']}")
                    if c.button('Capturer la sélection sans GPU'):
                        safe(lambda:submit('unreal_capture_set',{'selections':list(state['unreal_selections']),
                            'engine_root':state['unreal_engine'],'host_project':state['unreal_host']}))
                    if c.button('Vider la sélection'): state['unreal_selections']=[]
                field('unreal_material','Matériau Unreal (chemin asset)')
                if c.button('Préparer le matériau contrôlé de démonstration'):
                    state['unreal_shader_type']='FCysfMaterialPreviewPS'
                    safe(lambda:submit('unreal_capture',{'kind':'material_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                        'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter']}))
                field('unreal_material_inputs_file','Entrées matériau JSON (vide : cinq jeux prédéfinis)')
                if c.button('Préparer le matériau à paramètres scalaires et vectoriels'):
                    state['unreal_shader_type']='FCysfMaterialPreviewPS'
                    def parameter_fixture():
                        suite={'material_inputs':json.loads(Path(state['unreal_material_inputs_file']).read_text(encoding='utf-8-sig'))} if state['unreal_material_inputs_file'] else {}
                        submit('unreal_capture',{'kind':'material_parameters_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                            'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter'],**suite})
                    safe(parameter_fixture)
                field('unreal_texture_inputs_file','Entrées texture JSON (vide : jeux prédéfinis du profil)')
                if c.button('Préparer le matériau texturé (point, répétition / clamp)'):
                    state['unreal_shader_type']='FCysfMaterialTexturePS'
                    def texture_fixture():
                        suite={'material_texture_inputs':json.loads(Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig'))} if state['unreal_texture_inputs_file'] else {}
                        submit('unreal_capture',{'kind':'material_texture_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                            'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter'],**suite})
                    safe(texture_fixture)
                if c.button('Préparer le matériau bilinéaire à mips explicites'):
                    state['unreal_shader_type']='FCysfMaterialMipPS'
                    def mip_fixture():
                        suite={'material_texture_inputs':json.loads(Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig'))} if state['unreal_texture_inputs_file'] else {}
                        submit('unreal_capture',{'kind':'material_mips_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                            'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter'],**suite})
                    safe(mip_fixture)
                if c.button('Préparer le matériau trilinéaire à LOD fractionnaires'):
                    state['unreal_shader_type']='FCysfMaterialTrilinearPS'
                    def trilinear_fixture():
                        suite={'material_texture_inputs':json.loads(Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig'))} if state['unreal_texture_inputs_file'] else {}
                        submit('unreal_capture',{'kind':'material_trilinear_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                            'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter'],**suite})
                    safe(trilinear_fixture)
                if c.button('Préparer le matériau Texture2DArray à plusieurs couches'):
                    state['unreal_shader_type']='FCysfMaterialArrayPS'
                    def array_fixture():
                        suite={'material_texture_inputs':json.loads(Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig'))} if state['unreal_texture_inputs_file'] else {}
                        submit('unreal_capture',{'kind':'material_array_fixture','engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                            'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter'],**suite})
                    safe(array_fixture)
                if c.button('Capturer les shaders du matériau'):
                    safe(lambda:submit('unreal_capture',{'kind':'material','material':state['unreal_material'],'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                        'backend':['d3d12','vulkan'][state['unreal_backend']], 'feature_level':['sm5','sm6'][state['unreal_feature_level']] if state['unreal_backend']==1 else 'sm6','adapter':state['unreal_adapter']}))
                field('unreal_material_index','Index de capture du matériau')
                if c.button('Extraire le job sélectionné'):
                    safe(lambda:submit('unreal_capture',{'kind':'debug_dump','source':state['unreal_material_index'],'shader_type':state['unreal_shader_type'],
                        'permutation':state['unreal_permutation'],'vertex_factory':state['unreal_vf'],'engine_root':state['unreal_engine'],'host_project':state['unreal_host']}))
                field('unreal_filter','Filtrer le catalogue')
                selected_types=[row for row in state['unreal_types'] if state['unreal_filter'].lower() in (row['name']+' '+row['family']+' '+row['stage']).lower()]
                if state['unreal_types']:
                    c.text_dim(f"{len(selected_types)} / {len(state['unreal_types'])} types enregistrés dans ce projet")
                    if i.begin_table('unreal_types',3,i.TableFlags_.borders|i.TableFlags_.scroll_y,outer_size=c.dp2(-1,150)):
                        for title in ('Type','Famille','Étape'): i.table_setup_column(title)
                        i.table_headers_row()
                        for row in selected_types[:300]:
                            i.table_next_row()
                            for col,key in enumerate(('name','family','stage')):
                                i.table_set_column_index(col)
                                if key=='name':
                                    clicked,_=i.selectable(row[key],row[key]==state['unreal_shader_type'])
                                    if clicked: state['unreal_shader_type']=row[key]
                                else: i.text_unformatted(row[key])
                        i.end_table()
                field('unreal_capture','Dossier capture Unreal')
                if c.button('Importer la capture'):
                    safe(lambda:submit('unreal_import',{'capture':str(Path(state['unreal_capture']).resolve())}))
                field('unreal_experiment','Expérience Unreal')
                if c.button('Ouvrir l’expérience Unreal'):
                    safe(lambda:state.update(unreal_report=unreal.report(state['unreal_experiment'])))
                i.end_disabled()
                c.end_section()
            r=state['unreal_report']
            if not r: return
            selection=r['capture']['selection']
            c.text_dim(r['capture']['engine_version']+' | '+selection['shader_format'])
            c.text_dim(f"{selection['family']} / {selection.get('shader_type','')} / {selection['stage']} / {selection['entry']}")
            c.text_dim(f"Permutation {selection.get('permutation_id',0)} | Vertex factory : {selection.get('vertex_factory','')}")
            c.text_faint('Route : Unreal. La capture seule ne fournit pas les ressources et l’état nécessaires à un replay autonome.')
            def compile_reason(node):
                return node['reason'].split(';')[0] if node['status']=='compiled' and node['result'].get('host_validations') else node['reason']
            host_labels={'passed':'correctes','rejected_outputs':'rejetées','error':'erreur de test','inconclusive':'non concluantes'}
            if i.begin_table('unreal_variants',4,i.TableFlags_.borders|i.TableFlags_.row_bg):
                for title in ('Variante','Compilation','Sorties hôte','Conclusion compilation'): i.table_setup_column(title)
                i.table_headers_row()
                for index,node in enumerate(r['variants']):
                    i.table_next_row(); i.table_set_column_index(0)
                    clicked,_=i.selectable(node['id'],index==state['unreal_variant'])
                    if clicked: state['unreal_variant']=index
                    i.table_set_column_index(1); i.text_unformatted(node['status'])
                    records=node['result'].get('host_validations',[])
                    i.table_set_column_index(2); c.text_dim(host_labels.get(records[-1]['state'],'non vérifiées') if records else 'non vérifiées')
                    i.table_set_column_index(3); i.text_wrapped(compile_reason(node))
                i.end_table()
            node=r['variants'][min(state['unreal_variant'],len(r['variants'])-1)]
            suite=r['capture'].get('material_context',{}).get('input_suite')
            if suite:
                trilinear=suite['oracle']=='trilinear_emissive_coarse_grid4_v1'
                arrayed=suite['oracle']=='point_array_emissive_v1'
                textured=arrayed or trilinear or suite['oracle'] in ('point_texture_emissive_v1','bilinear_mip_emissive_grid16_v1')
                mipped=trilinear or suite['oracle']=='bilinear_mip_emissive_grid16_v1'
                formula='Texture2DArray * Gain, couche entière, mip 0, point' if arrayed else 'trilinéaire * Gain, LOD par pas de 1/16, grille du mip supérieur / 4' if trilinear else 'bilinéaire * Gain, LOD entier, UV grille 1/16 texel' if mipped else 'échantillon Texture2D * Gain, mip 0, point' if textured else 'max(0, Color * Gain + Bias)'
                c.text_dim(f"Paramètres Material : {len(suite['cases'])} jeux x 5 tailles | {formula} | RGBA16F")
                if c.begin_section('Entrées du matériau',args.unreal_show_inputs):
                    for case in suite['cases']:
                        details=f"texture={case['texture']} | UV={case['uv_scale']} + {case['uv_offset']}" if textured else f"Color={case['color']} | Bias={case['bias']}"
                        i.text_wrapped(f"{case['id']} : {details} | Gain={case['gain']}"+(f" | LOD={case['lod']}" if mipped else '')+(f" | couche={case['layer']}" if arrayed else ''))
                    for dep in r['capture'].get('material_context',{}).get('dependencies',[]):
                        i.text_wrapped(f"{dep['key']} : {dep['width']} x {dep['height']} | {dep['mips']} mips"+(f" | {dep['layers']} couches" if 'layers' in dep else '')+f" | {dep['format']} | {dep['filter']} / {dep['address']} | SHA256 {dep['asset_sha256'][:16]}")
                    c.end_section()
            validations=node['result'].get('host_validations',[])
            if validations:
                latest=validations[-1]; receipt=latest.get('receipt') or {}; assessment=latest.get('assessment') or receipt
                c.callout('success' if latest['state']=='passed' else 'warning',
                    f"Sorties {host_labels[latest['state']]} | {latest['workload_id']} | {len(assessment.get('cases',[]))} cas | {receipt.get('hardware',{}).get('name','')} | aucun gain mesuré")
                if c.begin_section('Résultats du workload',latest['state']!='passed'):
                    if latest.get('error'): i.text_wrapped(latest['error'])
                    visible_cases=assessment.get('cases',[])
                    if suite:
                        ids=['']+[case['id'] for case in suite['cases']]
                        index=ids.index(state['unreal_input_id']) if state['unreal_input_id'] in ids else 0
                        _,index=i.combo('Jeu de paramètres',index,['Tous']+ids[1:]); state['unreal_input_id']=ids[index]
                        if state['unreal_input_id']: visible_cases=[case for case in visible_cases if case.get('input_id')==state['unreal_input_id']]
                        c.text_dim(f"{len(visible_cases)} images affichées ; verdict calculé sur les {len(receipt.get('cases',[]))} cas conservés")
                    if i.begin_table('host_cases',5,i.TableFlags_.borders|i.TableFlags_.row_bg):
                        for title in ('Cas','Groupes X / image','Sorties','Éléments différents','Premier écart (lu / attendu)'): i.table_setup_column(title)
                        i.table_headers_row()
                        for case in visible_cases:
                            first=next(iter(case.get('first_mismatches',[])),None)
                            detail=f"i={first['index']} : {first['actual']} / {first['expected']}" if first else 'aucun'
                            if 'shader_exercised' in case: detail=f"Shader observé : {'oui' if case['shader_exercised'] else 'non'} ; référence stable : {'oui' if case['stable'] else 'non'}"
                            dimensions=str(case['groups_x']) if 'groups_x' in case else f"{case['width']} x {case['height']}"
                            failures=case.get('failed_elements',case.get('comparisons',{}).get('candidate',{}).get('failed_channels',0))
                            values=(case['id'],dimensions,'correctes' if case['passed'] else 'non validées',str(failures),detail)
                            i.table_next_row()
                            for col,value in enumerate(values): i.table_set_column_index(col); i.text_wrapped(value)
                        i.end_table()
                    for companion in receipt.get('companions',[]): c.text_dim('Compagnon : '+companion['shader_type']+' | '+companion['artifact_sha256'][:16])
                    if c.button('Copier les preuves du workload'): i.set_clipboard_text(json.dumps(latest,indent=2,ensure_ascii=False))
                    c.end_section()
            from cyshaderforge.unreal_validation import adapter_for
            adapter=adapter_for(r['capture'])
            if adapter:
                c.text_dim('Adaptateur : '+adapter['id'])
                replay_ready=node['result'].get('compilation',{}).get('artifact_encoding')==adapter['artifact_encoding']
                if adapter['selection']['family']=='material' and (not r['capture'].get('material_context') or not r['capture'].get('uniform_buffer_layouts',{}).get('Material')):
                    replay_ready=False; c.text_dim('Recréer une capture depuis l’index du matériau contrôlé pour conserver son asset et ses uniformes.')
                if not replay_ready: c.text_dim('Recompiler la capture dans une nouvelle expérience avec le plugin actuel pour activer ce replay.')
                i.begin_disabled(active or node['status'] not in ('compiled','host_validated') or not replay_ready)
                if c.button('Vérifier les sorties de cette variante dans Unreal'):
                    safe(lambda:submit('unreal_validate',{'experiment':state['unreal_experiment'],'variant':node['id'],
                        'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter']}))
                i.end_disabled()
            else: c.text_dim('Ce shader peut être testé dans une scène déclarée avec une sonde de couverture ; les scénarios contrôlés ont leur propre adaptateur.')
            if c.begin_section('Validation dans une scène Unreal',bool(state['unreal_scene'])):
                field('unreal_scene','Fichier scene.json')
                field('unreal_scene_probe','ID de la variante sonde (volontairement différente)')
                c.text_dim('Chaque caméra doit observer la sonde. Référence répétée et restaurée ; comparaison des images, sans mesure de gain.')
                i.begin_disabled(active or node['status']!='compiled' or not state['unreal_scene'] or not state['unreal_scene_probe'])
                if c.button('Tester cette variante dans la scène'):
                    safe(lambda:submit('unreal_scene_validate',{'experiment':state['unreal_experiment'],'variant':node['id'],
                        'probe_variant':state['unreal_scene_probe'],'scene':state['unreal_scene'],'engine_root':state['unreal_engine'],
                        'host_project':state['unreal_host'],'backend':['d3d12','vulkan'][state['unreal_backend']],'adapter':state['unreal_adapter']}))
                i.end_disabled(); c.end_section()
            c.callout('info','Compilation : '+compile_reason(node))
            compilation=node['result'].get('compilation',{})
            for diagnostic in compilation.get('diagnostics',[]): i.text_wrapped(diagnostic)
            key=('unreal',state['unreal_experiment'],node['id'])
            if key!=diff_key:
                with History(Path(state['unreal_experiment']),writable=False) as history:
                    before=(history.source_dir(node['parent'] or r['baseline'])/'source.hlsl').read_text(encoding='utf8')
                    after=(history.source_dir(node['id'])/'source.hlsl').read_text(encoding='utf8')
                diff.set_texts(before,after,'cpp'); diff_key=key
            if c.begin_section('Comparaison des sources Unreal',True):
                diff_viewer('unreal_source_diff',diff_state,diff,c.dp2(0,200)); c.end_section()
            i.begin_disabled(active)
            if c.button('Préparer la transformation'):
                safe(lambda:submit('unreal_prepare',{'experiment':state['unreal_experiment'],'parent':node['id'],'scene':state['unreal_scene']}))
            i.same_line()
            if c.button('Copier le contexte Unreal'): i.set_clipboard_text(state['unreal_prompt'])
            c.text_dim('HLSL complet proposé')
            _,state['unreal_code']=i.input_text_multiline('##unreal_proposal',state['unreal_code'],c.dp2(-1,220))
            field('transformation_file','Recette JSON (optionnelle)')
            if c.primary_button('Compiler la proposition dans Unreal'):
                safe(lambda:submit('unreal_propose',{'experiment':state['unreal_experiment'],'parent':node['id'],'code':state['unreal_code'],
                    'engine_root':state['unreal_engine'],'host_project':state['unreal_host']}))
            field('unreal_export','Dossier export Unreal')
            if c.button('Exporter l’expérience Unreal'):
                safe(lambda:submit('unreal_export',{'experiment':state['unreal_experiment'],'destination':state['unreal_export']}))
            i.end_disabled()

        def draw_unreal_jobs(active):
            c.callout('info','Jobs réellement observés : type, étape, vertex factory et permutation. Le lot compile chaque contexte séparément et conserve les essais pour reprendre après interruption. La compilation ne valide pas les sorties.')
            field('unreal_engine','Installation Unreal'); field('unreal_host','Projet hôte .uproject')
            field('unreal_material_index','Index de captures natives ou de dumps'); field('unreal_jobs_query','Filtrer les jobs observés')
            i.begin_disabled(active)
            if c.button('Indexer les jobs observés'):
                safe(lambda:submit('unreal_jobs',{'source':state['unreal_material_index'],'query':state['unreal_jobs_query'],'limit':100}))
            result=state['unreal_jobs_result']
            if result:
                if c.begin_section('Couverture des captures filtrées',False):
                    for cell in result.get('coverage',{}).get('cells',[]):
                        c.text_dim(f"{cell['shader_format']} / {cell['family']} / {cell['stage']} : {cell['jobs']} captures")
                    c.end_section()
                if result['errors'] and c.begin_section('Diagnostics des captures',False):
                    for error in result['errors']: i.text_wrapped(json.dumps(error,ensure_ascii=False))
                    c.end_section()
                c.text_dim(f"{len(result['jobs'])} affichés / {result['total']} correspondances | {len(result['errors'])} entrées non lisibles | {len(state['unreal_job_ids'])} sélectionnés (maximum 64)")
                if i.begin_table('observed_jobs',6,i.TableFlags_.borders|i.TableFlags_.row_bg|i.TableFlags_.scroll_y,outer_size=c.dp2(-1,190)):
                    for title in ('Choix / Type','Famille','Étape','Format cible','Vertex factory','Permutation'): i.table_setup_column(title)
                    i.table_headers_row()
                    for row in result['jobs']:
                        selected=row['id'] in state['unreal_job_ids']; s=row['selection']; i.table_next_row(); i.table_set_column_index(0)
                        changed,checked=i.checkbox(s['shader_type']+'##'+row['id'],selected)
                        if changed:
                            if checked and len(state['unreal_job_ids'])<64: state['unreal_job_ids'].add(row['id'])
                            elif not checked: state['unreal_job_ids'].discard(row['id'])
                        for col,value in enumerate((s['family'],s['stage'],s['shader_format'],s['vertex_factory'],str(s['permutation'])),1):
                            i.table_set_column_index(col); c.text_dim(value)
                    i.end_table()
                if result['next_offset'] is not None and c.button('Page suivante'):
                    safe(lambda:submit('unreal_jobs',{'source':state['unreal_material_index'],'query':state['unreal_jobs_query'],'limit':100,'offset':result['next_offset']}))
            if state['unreal_job_ids'] and c.button('Créer un lot avec les jobs sélectionnés'):
                safe(lambda:submit('unreal_batch_create',{'source':state['unreal_material_index'],'job_ids':sorted(state['unreal_job_ids'])}))
            field('unreal_batch','Dossier du lot Unreal')
            if c.button('Ouvrir / actualiser le lot'): safe(lambda:submit('unreal_batch_inspect',{'batch':state['unreal_batch']}))
            _,state['unreal_batch_max']=i.input_int('Jobs à traiter',state['unreal_batch_max']); state['unreal_batch_max']=max(1,min(64,state['unreal_batch_max']))
            _,state['unreal_batch_retry']=i.checkbox('Réessayer les erreurs techniques',state['unreal_batch_retry'])
            if c.primary_button('Compiler / reprendre le lot'):
                safe(lambda:submit('unreal_batch_run',{'batch':state['unreal_batch'],'engine_root':state['unreal_engine'],'host_project':state['unreal_host'],
                    'max_jobs':state['unreal_batch_max'],'retry_errors':state['unreal_batch_retry']}))
            i.end_disabled()
            batch=state['unreal_batch_result']
            if batch:
                c.text_dim('État : '+json.dumps(batch['counts'],ensure_ascii=False))
                if c.begin_section('Couverture des compilations du lot',False):
                    for cell in batch.get('coverage',{}).get('cells',[]):
                        c.text_dim(f"{cell['shader_format']} / {cell['family']} / {cell['stage']} : "+json.dumps(cell['states'],ensure_ascii=False))
                    c.end_section()
                if i.begin_table('unreal_batch_jobs',6,i.TableFlags_.borders|i.TableFlags_.row_bg|i.TableFlags_.scroll_y,outer_size=c.dp2(-1,220)):
                    for title in ('Type (ouvrir son expérience)','Étape','Format cible','VF / permutation','Résultat','Tentatives'): i.table_setup_column(title)
                    i.table_headers_row()
                    for job in batch['batch']['jobs']:
                        i.table_next_row(); i.table_set_column_index(0)
                        clicked,_=i.selectable(job['selection']['shader_type']+'##batch-'+job['id'],False)
                        if clicked and job['attempts'] and job['attempts'][-1].get('experiment'):
                            def open_job(job=job):
                                from cyshaderforge import unreal
                                path=str(Path(state['unreal_batch'])/job['attempts'][-1]['experiment'])
                                state.update(unreal_experiment=path,unreal_report=unreal.report(path),unreal_variant=0)
                            safe(open_job)
                        vf=job['selection']['vertex_factory'] or 'aucune'
                        for col,value in enumerate((job['selection']['stage'],job['selection']['shader_format'],f"{vf} / {job['selection']['permutation']}",job['state'],str(len(job['attempts']))),1):
                            i.table_set_column_index(col); c.text_dim(value)
                    i.end_table()
            field('unreal_batch_export','Dossier export du lot')
            i.begin_disabled(active)
            if c.button('Exporter le lot et ses preuves'):
                safe(lambda:submit('unreal_batch_export',{'batch':state['unreal_batch'],'destination':state['unreal_batch_export']}))
            i.end_disabled()

        def draw_options():
            if c.begin_properties("options"):
                c.property(c.tr("Language")); changed,index=i.combo("##lang",0 if state["lang"]=="en" else 1,["English","Français"])
                if changed: state["lang"]=("en","fr")[index]; c.set_locale(state["lang"])
                themes=["mid-grey","light-grey","amber-night","violet","navy"]
                c.property(c.tr("Theme")); changed,index=i.combo("##theme",themes.index(state["theme"]),themes)
                if changed: state["theme"]=themes[index]; c.set_theme(state["theme"])
                c.property(c.tr("Text size")); changed,state["font"]=i.slider_float("##font",state["font"],13.,24.)
                if changed: i.get_style().font_scale_main=state["font"]/17.
                c.end_properties()
            if c.button(label("Save preferences")): safe(lambda:write_json(settings,{k:state[k] for k in ("lang","theme","font")}))
            field("config_file","Configuration file")
            if c.button(label("Save configuration")): safe(save_config)
            i.same_line()
            if c.button(label("Load configuration")):
                def restore():
                    cfg=json.loads(Path(state["config_file"]).read_text())
                    if cfg["schemaVersion"]!=1: raise ValueError("Unknown configuration version")
                    state["project_file"]=cfg["project"]; state["adapter"]=cfg["adapter"]; state["conditions"]=cfg["conditions"]
                    state["strategy"]=list(STRATEGIES).index(cfg["strategy"]); load()
                safe(restore)
            _,state["autosave"]=i.checkbox(label("Autosave configuration"),state["autosave"])
            c.section_title(c.tr("Licenses"))
            for text in ("CyShaderForge: MIT — LICENCES/", "CyToolsCore 0.10.1: MIT — github.com/MrMybal/CyToolsCore",
                         "CyUI 1.2.0: MIT — github.com/MrMybal/CyUI", "Dear ImGui / imgui-bundle: MIT", "DXC: Microsoft / LLVM; Vulkan-Headers / SPIRV-Reflect: LICENCES/"):
                i.text_unformatted(text)

        def gui():
            state["frame"]+=1
            if state["job"]:
                state["job"]=runtime.get_job(actor,state["job"]["jobId"])
                job=state["job"]
                if job["state"] in ("Completed","Failed","Cancelled") and state["completed"]!=job["jobId"]:
                    state["completed"]=job["jobId"]; state["log"]+=json.dumps(job.get("error") or job.get("progress"),ensure_ascii=False)+"\n"
                    if job["state"]=="Completed":
                        output=job["outputs"]
                        safe(lambda:state.update(memory_result=memory.search(state['memory_query'],limit=50)))
                        is_unreal=isinstance(output.get('report'),dict) and output['report'].get('mode')=='unreal_host'
                        if is_unreal:
                            state['unreal_report']=output['report']; state['unreal_experiment']=output.get('experiment',state['unreal_experiment'])
                            state['unreal_variant']=next((n for n,v in enumerate(output['report']['variants']) if v['id']==output.get('variant')),len(output['report']['variants'])-1)
                            state['unreal_backend']=int('VULKAN' in output['report']['capture']['selection']['shader_format'])
                            state['unreal_feature_level']=int('SM5' not in output['report']['capture']['selection']['shader_format'])
                        elif "experiment" in output: state["experiment"]=output["experiment"]
                        if "report" in output and isinstance(output["report"],dict) and not is_unreal:
                            state["report"]=output["report"]
                            state["variant_index"]=min(state["variant_index"],len(output["report"]["variants"])-1)
                        if "selected" in output: safe(refresh)
                        if "prompt" in output:
                            if 'selection' in output['prompt']:
                                state['unreal_prompt']=json.dumps(output,indent=2,ensure_ascii=False); state['unreal_code']=output['prompt']['source']
                            else: state["prompt"]=json.dumps(output,indent=2,ensure_ascii=False); state["proposal"]=output["prompt"]["source"]
                        if 'shader_types' in output.get('metadata',{}): state['unreal_types']=output['metadata']['shader_types']
                        if 'debug_dumps' in output.get('metadata',{}): state['unreal_material_index']=str(Path(output['directory'])/'material-capture.json')
                        if output.get('metadata',{}).get('kind')=='CyShaderForge.UnrealCaptureIndex':
                            state['unreal_material_index']=output['index']; state['unreal_jobs_result']=None; state['unreal_job_ids']=set()
                        if output.get('metadata',{}).get('producer')=='CyShaderForge.Unreal': state['unreal_capture']=output['directory']
                        if isinstance(output.get('scene'),str): state['unreal_scene']=output['scene']
                        if "adapters" in output: state["adapters"]=output["adapters"]
                        if output.get('scope')=='compilation_only': state['compilation']=json.dumps(output,indent=2,ensure_ascii=False)
                        if 'capabilities' in output: state['capabilities']=output['capabilities']
                        if 'jobs' in output and 'index' in output: state['unreal_jobs_result']=output
                        if 'batch' in output and 'counts' in output:
                            state['unreal_batch_result']=output; state['unreal_batch']=output['directory']
                    else: state["error"]=json.dumps(job.get("error"),ensure_ascii=False)
            active=bool(state["job"] and state["job"]["state"] not in ("Completed","Failed","Cancelled"))
            c.heading("CyShaderForge",1)
            c.text_dim("HLSL / DirectX 12 & Vulkan / CyToolsCore MCP & SDK")
            if active:
                job=state["job"]; c.progress_bar(job["progress"]["percent"]/100,overlay=job["progress"].get("currentStep",job["state"]))
                if c.danger_button(label("Stop")): runtime.cancel(actor,job["jobId"])
            if state["error"]: c.callout("error",state["error"])
            if i.begin_tab_bar("main"):
                for tab,title in enumerate(("Project","Variants","Agent / MCP","Options","Coverage","Unreal","Mémoire","Lots Unreal")):
                    flags=i.TabItemFlags_.set_selected if state["frame"]==1 and tab==args.tab else 0
                    opened,_=i.begin_tab_item(label(title),flags=flags)
                    if opened:
                        if tab==0: draw_project(active)
                        elif tab==1: draw_variants(active)
                        elif tab==2: draw_agent(active)
                        elif tab==3: draw_options()
                        elif tab==5: draw_unreal(active)
                        elif tab==6: draw_memory(active)
                        elif tab==7: draw_unreal_jobs(active)
                        else:
                            i.begin_disabled(active)
                            if c.button(label('Refresh capabilities')): safe(lambda:submit('capabilities',{'backend':state['project']['backend'],'adapter':state['adapter']}))
                            i.end_disabled()
                            coverage=state['capabilities']
                            if coverage:
                                c.text_dim(coverage['backend']+' | '+coverage['hardware']['name'])
                                if i.begin_table('coverage',5,i.TableFlags_.borders|i.TableFlags_.row_bg):
                                    for title in ('Stage','Compile','Execute','Validate','Benchmark'): i.table_setup_column(c.tr(title))
                                    i.table_headers_row()
                                    for row in coverage['stages']:
                                        i.table_next_row()
                                        for col,key in enumerate(('stage','compilation','execution','validation','benchmark')):
                                            i.table_set_column_index(col); i.text_unformatted(str(row[key]) if key=='stage' else c.tr('Yes' if row[key] else 'No'))
                                    i.end_table()
                                if coverage.get('raster_states'):
                                    i.text_wrapped('Raster : jusqu’à 8 cibles, blending et masques par cible, profondeur/stencil, MSAA couleur (selon GPU).')
                                    i.text_wrapped('Lecture profondeur/stencil : simple échantillon. Résolution couleur séparée du temps GPU du draw.')
                                if coverage['hardware'].get('graphics_features',{}).get('mesh'):
                                    i.text_wrapped('Mesh / amplification : groupes directs, payloads et ressources du projet ; limites vérifiées sur le GPU.')
                                if coverage.get('descriptor_arrays'):
                                    i.text_wrapped('Tableaux de descripteurs de taille fixe : buffers, textures, samplers et constantes. Indexation uniforme.')
                                if coverage.get('ray_pipeline',{}).get('execution'):
                                    i.text_wrapped('Ray tracing dédié : raygeneration, miss, closesthit, anyhit, callable et intersection. Shader tables et AS natives.')
                                if coverage.get('compute_sequences'):
                                    i.text_wrapped('Compute multipasse : 2 à 16 passes, ressources GPU partagées, temps total et par passe.')
                                if coverage.get('ray_query',{}).get('execution'):
                                    i.text_wrapped('Ray tracing inline : RayQuery, triangles opaques et instances. Le pipeline dédié se configure avec les exemples Ray tracing.')
                                for text in coverage['limits']: i.text_wrapped(text)
                            else: c.text_dim(c.tr('Compilation does not validate outputs or measure a gain.'))
                        i.end_tab_item()
                i.end_tab_bar()
            if c.begin_section(label("Logs"),False):
                if c.button(label("Copy logs")): i.set_clipboard_text(state["log"])
                i.input_text_multiline("##logs",state["log"],c.dp2(-1,140),i.InputTextFlags_.read_only); c.end_section()
            c.render_notifications()
            if args.smoke_test and state["frame"]>=12: runner.app_shall_exit=True
        runner.callbacks.show_gui=gui
        if args.tab==4:
            safe(lambda:submit('capabilities',{'backend':state['project']['backend'],'adapter':state['adapter']}))
        h.run(runner)
        if args.capture:
            image=h.final_app_window_screenshot()
            # imgui-bundle returns a CPU RGB image; the screenshot is only a UI QA artifact.
            import numpy as np
            from PIL import Image
            Image.fromarray(np.asarray(image)).save(args.capture)

if __name__=="__main__":
    import ctypes
    import faulthandler
    ctypes.windll.kernel32.SetErrorMode(0x0001|0x0002)
    fault_file=ROOT/"data/logs/desktop-native.log"; fault_file.parent.mkdir(parents=True,exist_ok=True)
    fault_stream=fault_file.open("a",encoding="utf-8")
    faulthandler.enable(file=fault_stream)
    try: main()
    except Exception:
        log=ROOT/"data/logs/desktop-error.log"; log.parent.mkdir(parents=True,exist_ok=True); log.write_text(traceback.format_exc(),encoding="utf-8")
        if sys.stderr: traceback.print_exc()
        raise
