"""CyUI frontend over the same CyShaderForge jobs used by MCP and the CLI."""

from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import traceback
from copy import deepcopy
from tempfile import TemporaryDirectory
from uuid import uuid4
from imgui_bundle import imgui as i, hello_imgui as h
import cyui as c
from cyui_modules import __version__ as cyui_version
from cyui_modules.diff import DiffDocument, DiffState, diff_viewer
from cyshaderforge.app_paths import CONFIG_DIR, DATA_DIR, MANAGED, PORTABLE, saved_project_path, restored_project_path
from cyshaderforge.project import ROOT, confined, digest, load_project, write_json
from cyshaderforge.tool import create_runtime
from cyshaderforge.identity import local_actor
from cyshaderforge.chat import ChatPanel
from cyshaderforge.desktop_actions import CHOICE_FIELDS, CONTENTS, DOCUMENTS, FIELDS, FILE_FIELDS, THEMES, VIEWS, DesktopActions
from cyshaderforge.jobs import TERMINAL, CyToolError
from cyshaderforge.mcp_access import AccessProfile, save_profile, select_profile
from cyshaderforge.tool_cli import listen_local
from cyshaderforge.history import History, VALID
from cyshaderforge.experiment import report
from cyshaderforge.strategies import STRATEGIES
from cyshaderforge.pipeline import graphics, compile_only
from cyshaderforge.updater import CyInstaller
from cyshaderforge import __version__ as app_version
from cyshaderforge.documentation_help import open_help

TRANSLATIONS = {
    'Help': 'Aide',
    'Updates': 'Mises à jour',
    'Check for updates': 'Rechercher des mises à jour',
    'Previous version': 'Version précédente',
    'The CyInstaller installation needs repair. Run the trusted offline setup.':
        'L’installation CyInstaller doit être réparée. Relancez le setup hors ligne de confiance.',
    'An update is available. Open CyInstaller for details.':
        'Une mise à jour est disponible. Ouvrez CyInstaller pour consulter les détails.',
    'An update is ready. Open CyInstaller to install it.':
        'Une mise à jour est prête. Ouvrez CyInstaller pour l’installer.',
    "Project": "Projet",
    "Variants": "Variantes",
    "Agent / MCP": "Agent / MCP",
    "Options": "Options",
    "Open project": "Ouvrir le projet",
    "Project file": "Fichier du projet",
    "New demo project": "Nouveau projet de démonstration",
    "New project directory": "Dossier du nouveau projet",
    "Save source and tests": "Enregistrer le shader et les tests",
    "Run reference": "Exécuter la référence",
    "Stop": "Arrêter",
    "Experiment directory": "Dossier de l’expérience",
    "Open experiment": "Ouvrir l’expérience",
    "Shader source": "Code du shader",
    "Test cases": "Cas de test",
    "Count": "Éléments",
    "Absolute tolerance": "Tolérance absolue",
    "Relative tolerance": "Tolérance relative",
    "Conditions": "Conditions de mesure",
    "Adapter index": "Indice du GPU",
    "Test settings": "Réglages du test",
    "Select as parent": "Choisir comme parent",
    "Export directory": "Dossier d’export",
    "Export selected": "Exporter la sélection",
    "Source comparison": "Comparaison des sources",
    "Validation / measurements": "Validation / mesures",
    "Refresh": "Actualiser",
    "No experiment": "Aucune expérience",
    "Run a reference or open a saved experiment.": "Exécutez une référence ou ouvrez une expérience enregistrée.",
    "Strategy": "Stratégie",
    "Prepare context": "Préparer le contexte",
    "Copy context": "Copier le contexte",
    "Submit proposal": "Soumettre la proposition",
    "Complete candidate HLSL": "Code HLSL complet de la variante",
    "Provider": "Fournisseur",
    "Model": "Modèle",
    "Changes": "Modifications",
    "Language": "Langue",
    "Theme": "Thème",
    "Text size": "Taille du texte",
    "Save preferences": "Enregistrer les préférences",
    "Configuration file": "Fichier de configuration",
    "Save configuration": "Enregistrer la configuration",
    "Load configuration": "Charger la configuration",
    "Autosave configuration": "Enregistrer la configuration au lancement",
    "Licenses": "Licences",
    "Ready": "Prêt",
    "Job": "Tâche",
    "Use CyMCPSDK to request context, propose a transformation and inspect the result. No model is required in this application.": "Utilisez le MCP CyMCPSDK pour demander le contexte, proposer une transformation et consulter son résultat. Aucun modèle n’est requis dans l’application.",
    "The selected variant is correct only on the listed test cases. Performance belongs to this hardware configuration.": "La variante est correcte sur les seuls tests indiqués. Les performances concernent cette configuration matérielle.",
    "Save the project before measuring edited source or tests.": "Enregistrez le projet avant de mesurer le code ou les tests modifiés.",
    "Include dependencies and resources": "Dépendances et ressources",
    "Logs": "Journal",
    "Copy logs": "Copier le journal",
    "Constants (JSON)": "Constantes (JSON)",
    "Apply constants": "Appliquer les constantes",
    "Input file": "Fichier d’entrée",
    "Expected file": "Fichier de référence",
    "Backend": "Backend",
    "Discover GPUs": "Détecter les GPU",
    "Execution target": "Cible d’exécution",
    "ADB device (optional)": "Appareil ADB (facultatif)",
    "Save the backend choice before running a new experiment.": "Enregistrez le choix du backend avant de lancer une nouvelle expérience.",
    "Example project": "Projet d’exemple",
    "Compile only": "Compiler uniquement",
    "Advanced project JSON": "Configuration JSON avancée",
    "Apply project JSON": "Appliquer la configuration JSON",
    "Compilation does not validate outputs or measure a gain.": "Compiler ne valide pas les sorties et ne mesure aucun gain.",
    "Shader stage": "Étape du shader",
    "Compilation result": "Résultat de compilation",
    "No execution tests in this compile-only project.": "Ce projet de compilation ne contient aucun test d’exécution.",
    "Coverage": "Prise en charge",
    "Refresh capabilities": "Actualiser les capacités",
    "Stage": "Étape",
    "Compile": "Compiler",
    "Execute": "Exécuter",
    "Validate": "Valider",
    "Benchmark": "Mesurer",
    "Yes": "Oui",
    "No": "Non",
}

EXAMPLES = [
    ('Compute: scalar buffers', 'app/demo/{scalar}'),
    ('Compute: structures', 'app/demo/resources/structured/project.{backend}.cysf.json'),
    ('Compute : tableaux de buffers', 'app/demo/advanced/descriptor-buffers/project.{backend}.cysf.json'),
    ('Compute : tableaux de textures', 'app/demo/advanced/descriptor-textures/project.{backend}.cysf.json'),
    ('Compute : trois passes buffer', 'app/demo/advanced/sequence-buffer/project.{backend}.cysf.json'),
    ('Compute : trois passes texture', 'app/demo/advanced/sequence-texture/project.{backend}.cysf.json'),
    ('Ray tracing inline : triangles', 'app/demo/advanced/ray-query/project.{backend}.cysf.json'),
    *[
        (f'Ray tracing : {name}', f'app/demo/ray-scenes/{name}/project.{{backend}}.cysf.json')
        for name in ('indexed-uint16', 'indexed-uint32', 'multi-record', 'record-data')
    ],
    *[
        (f'Ray tracing : {stage}', f'app/demo/ray-pipelines/{stage}/project.{{backend}}.cysf.json')
        for stage in ('raygeneration', 'miss', 'closesthit', 'anyhit', 'callable', 'intersection')
    ],
    ('Compute: textures + sampler', 'app/demo/resources/sampler/project.{backend}.cysf.json'),
    ('Raster: pixel', 'app/demo/graphics/pixel/project.{backend}.cysf.json'),
    ('Raster: vertex', 'app/demo/graphics/vertex/project.{backend}.cysf.json'),
    ('Raster: geometry', 'app/demo/graphics/geometry/project.{backend}.cysf.json'),
    ('Raster: hull', 'app/demo/graphics/hull/project.{backend}.cysf.json'),
    ('Raster: domain', 'app/demo/graphics/domain/project.{backend}.cysf.json'),
    ('Raster: textures', 'app/demo/graphics/textured/project.{backend}.cysf.json'),
    ('Raster: indexed', 'app/demo/graphics/indexed/project.{backend}.cysf.json'),
    ('Raster: 8 cibles MRT', 'app/demo/graphics/mrt/project.{backend}.cysf.json'),
    ('Raster: blending MRT', 'app/demo/graphics/mrt-blend/project.{backend}.cysf.json'),
    ('Raster: profondeur', 'app/demo/graphics/depth-export/project.{backend}.cysf.json'),
    ('Raster: stencil', 'app/demo/graphics/stencil/project.{backend}.cysf.json'),
    ('Raster: MSAA 4x', 'app/demo/graphics/msaa-depth/project.{backend}.cysf.json'),
    ('Mesh : triangle', 'app/demo/mesh/mesh/project.{backend}.cysf.json'),
    ('Mesh : grille 3D', 'app/demo/mesh/mesh-grid/project.{backend}.cysf.json'),
    ('Amplification : payload', 'app/demo/mesh/amplification/project.{backend}.cysf.json'),
    ('Amplification : grille', 'app/demo/mesh/amplification-grid/project.{backend}.cysf.json'),
    ('Mesh : attributs primitifs', 'app/demo/mesh/mesh-primitive/project.{backend}.cysf.json'),
    ('Compile: mesh', 'app/demo/compile/mesh/project.{backend}.cysf.json'),
    ('Compile: amplification', 'app/demo/compile/amplification/project.{backend}.cysf.json'),
    ('Compile: ray library', 'app/demo/compile/ray-library/project.{backend}.cysf.json'),
]


def example_path(pattern, backend):
    relative = pattern.format(
        backend=backend, scalar="project.vulkan.cysf.json" if backend == "vulkan" else "project.cysf.json"
    )
    return DATA_DIR / 'examples' / Path(relative).relative_to('app/demo') if MANAGED else ROOT / relative


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument('--cy-updated-from', help=argparse.SUPPRESS)
    parser.add_argument('--check-updates', action='store_true', help='Open the installed CyInstaller update window')
    parser.add_argument("--theme", default=None)
    parser.add_argument("--lang", default=None)
    parser.add_argument("--experiment", default="")
    parser.add_argument("--capture", default="")
    parser.add_argument("--tab", type=int, default=0)
    parser.add_argument("--variant-index", type=int, default=0)
    parser.add_argument('--unreal-experiment', default='')
    parser.add_argument('--unreal-scene', default='')
    parser.add_argument('--unreal-scene-plan', default='')
    parser.add_argument('--unreal-engine', default=os.getenv('CYSF_UE_ENGINE', 'C:/UnrealEngine/UE_5.5'))
    parser.add_argument('--unreal-host', default=str(ROOT / 'integrations/unreal/Host/ShaderForgeHost.uproject'))
    parser.add_argument(
        '--unreal-input-id', default='', help='Initially filter Unreal parameterized Material results by input ID'
    )
    parser.add_argument(
        '--unreal-show-inputs',
        action='store_true',
        help='Initially expand the immutable Unreal material inputs and dependencies',
    )
    parser.add_argument('--memory-dir', default=None)
    parser.add_argument('--function-index-dir', default=None)
    parser.add_argument('--function-query', default='')
    parser.add_argument('--unreal-batch', default='')
    parser.add_argument('--unreal-scene-suite', default='')
    parser.add_argument('--quest-campaign', default='')
    parser.add_argument('--quest-show-campaign-prepare', action='store_true')
    parser.add_argument('--quest-show-campaign-preview', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=DATA_DIR / 'jobs')
    parser.add_argument('--mcp-port', type=int, help='Enable loopback MCP (0 selects a free port)')
    parser.add_argument('--mcp-profile', choices=list(AccessProfile), help='Local access profile (default: free)')
    parser.add_argument('--mcp-clients', help='JSON allowlist of external MCP tools available in the chat')
    parser.add_argument('--unreal-mcp-config', help='Use a running Unreal editor from a CyUEMCPSDK WriteMCPConfig export')
    parser.add_argument("--project", default=str(example_path('app/demo/{scalar}', 'd3d12')))
    parser.add_argument('--execution-target', choices=['desktop', 'android'], default='desktop')
    parser.add_argument('--android-device', default='')
    parser.add_argument('--quest-apk', default='')
    parser.add_argument('--quest-proof', default='')
    parser.add_argument(
        '--quest-show-material', action='store_true', help='Initially expand cooked Material validation'
    )
    parser.add_argument('--quest-probe', default='', help='Initially select a compiled Material coverage probe')
    parser.add_argument('--quest-scene-plan', default='', help='Cooked Android camera plan JSON')
    parser.add_argument('--quest-compute-plan', default='', help='Declared buffer compute plan JSON')
    parser.add_argument('--quest-show-buffer', '--quest-show-compute', action='store_true')
    args = parser.parse_args(argv)
    installer = CyInstaller()
    if not installer.startup():
        return
    if MANAGED:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        examples = DATA_DIR / 'examples'
        if not examples.exists():
            with TemporaryDirectory(dir=DATA_DIR) as directory:
                fresh = Path(directory) / 'examples'
                shutil.copytree(ROOT / 'app/demo', fresh)
                try:
                    fresh.rename(examples)
                except OSError:
                    if not examples.is_dir():
                        raise
    settings = CONFIG_DIR / "desktop.json"
    prefs = json.loads(settings.read_text()) if settings.exists() else {}
    state = {
        "project_file": args.project,
        "new_dir": str(DATA_DIR / "projects/MyShader"),
        "experiment": args.experiment,
        "project": None,
        "code": "",
        "report": None,
        "variant_index": max(0, args.variant_index),
        "case_index": 0,
        "adapter": 0,
        "conditions": "Desktop UI active; clocks/power not locked; other GPU workloads and ambient temperature unrecorded",
        "error": "",
        "job": None,
        "completed": "",
        "log": "",
        "proposal": "",
        "provider": "external-mcp-sdk",
        "model": "unspecified",
        "changes": "",
        "prompt": "",
        "strategy": 5,
        "export": str(DATA_DIR / "exports/selected"),
        "config_file": str(CONFIG_DIR / "generation.json"),
        "autosave": False,
        "frame": 0,
        "view": list(VIEWS)[args.tab] if 0 <= args.tab < len(VIEWS) else 'project',
        "focus": list(VIEWS)[args.tab] if 0 <= args.tab < len(VIEWS) else 'project',
        "constants_text": "",
        "adapters": [],
        "example": 0,
        "project_json": "",
        "compilation": "",
        "capabilities": None,
        "theme": args.theme or prefs.get("theme", "mid-grey"),
        "lang": args.lang or prefs.get("lang", "en"),
        "font": prefs.get("font", 17.0),
    }
    diff = DiffDocument()
    diff_state = DiffState()
    diff_key = None
    state.update(
        unreal_capture='',
        unreal_experiment=args.unreal_experiment,
        unreal_report=None,
        unreal_variant=max(0, args.variant_index),
        unreal_engine=args.unreal_engine,
        unreal_host=args.unreal_host,
        unreal_export=str(DATA_DIR / 'exports/unreal-selected'),
        unreal_code='',
        unreal_prompt='',
        unreal_catalog='',
        unreal_types=[],
        unreal_filter='',
        unreal_shader_type='FCysfSmokeCS',
        unreal_material='/Game/CysfDemo/M_Controlled',
        unreal_material_index='',
        unreal_permutation=0,
        unreal_vf='',
        unreal_material_inputs_file='',
        unreal_texture_inputs_file='',
        unreal_shader_format='',
        unreal_selections=[],
        unreal_input_id=args.unreal_input_id,
        unreal_scene=args.unreal_scene,
        unreal_scene_plan=args.unreal_scene_plan,
        unreal_scene_probe='',
        unreal_scene_kind=0,
    )
    from cyshaderforge.memory import TransformationMemory

    memory = TransformationMemory(args.memory_dir)
    state.update(
        functions_report=None,
        functions_query_result=None,
        functions_query=args.function_query,
        functions_pending=False,
        functions_pending_query=bool(args.function_query),
    )
    state.update(
        memory_query='',
        memory_result=memory.search(limit=50),
        memory_selected=0,
        memory_export=str(DATA_DIR / 'exports/transformation-dataset'),
        transformation_file='',
    )
    state.update(
        unreal_backend=0,
        unreal_feature_level=1,
        unreal_adapter=0,
        unreal_jobs_query='',
        unreal_jobs_result=None,
        unreal_job_ids=set(),
        unreal_batch=args.unreal_batch,
        unreal_batch_result=None,
        unreal_batch_max=8,
        unreal_batch_retry=False,
        unreal_batch_export=str(DATA_DIR / 'exports/unreal-batch'),
    )
    state.update(
        unreal_suite=args.unreal_scene_suite,
        unreal_suite_result=None,
        unreal_suite_max=16,
        unreal_suite_retry=False,
        unreal_suite_plan=str(ROOT / 'examples/unreal/scene-suite.v1.json'),
        unreal_suite_destination=str(DATA_DIR / 'scene-suites/MySuite'),
        unreal_suite_export=str(DATA_DIR / 'exports/unreal-scene-suite'),
    )
    state.update(execution_target=int(args.execution_target == 'android'), android_device=args.android_device)
    state.update(
        quest_apk=args.quest_apk,
        quest_destination=str(DATA_DIR / 'quest-proofs/trial'),
        quest_mode=0,
        quest_xr=False,
        quest_expected_hash='',
        quest_proof=args.quest_proof,
        quest_result=None,
        quest_package_destination=str(DATA_DIR / 'quest-packages/trial'),
        quest_baseline_apk='',
        quest_candidate_apk='',
        quest_map='/Game/CysfScene/Scene',
        quest_material='/Game/CysfScene/M_Surface.M_Surface',
        quest_probe=args.quest_probe,
        quest_scene_plan=args.quest_scene_plan,
        quest_compute_plan=args.quest_compute_plan or str(ROOT / 'examples/unreal/buffer-compute-plan.v1.json'),
    )
    state.update(
        quest_campaign=args.quest_campaign,
        quest_campaign_result=None,
        quest_campaign_preview=None,
        quest_campaign_max=16,
        quest_campaign_retry=False,
        quest_campaign_plan=str(ROOT / 'examples/unreal/android-campaign.v1.json'),
        quest_campaign_rows='[]',
        quest_campaign_destination=str(DATA_DIR / 'quest-campaigns/MyCampaign'),
        quest_campaign_export=str(DATA_DIR / 'exports/quest-campaign'),
    )
    c.register_translations("fr", TRANSLATIONS)
    c.set_locale(state["lang"])
    label = c.tr_label
    runner = h.RunnerParams()
    runner.app_window_params.window_title = "CyShaderForge"
    runner.app_window_params.window_geometry.size = (1280, 900)
    # The native ini writer expects an ANSI filename on Windows. The launcher
    # sets this copy as cwd, so its relative settings path stays ASCII even
    # when the portable folder itself contains Unicode characters.
    runner.ini_filename = os.path.relpath(CONFIG_DIR / "imgui.ini") if PORTABLE else str(CONFIG_DIR / "imgui.ini")
    runner.app_window_params.restore_previous_geometry = False
    if hasattr(runner.fps_idling, "fps_idle"):
        runner.fps_idling.fps_idle = 4

    def load():
        file = Path(state["project_file"]).resolve()
        project = load_project(file)
        source = confined(file.parent, project["source"]["file"])
        code = source.read_text(encoding="utf-8-sig")
        state.update(project=project, code=code, loaded_file=file, loaded_stamp=digest(file),
                     source_file=source, source_stamp=digest(source))
        state["saved_backend"] = state["project"]["backend"]
        state["adapters"] = []
        state["case_index"] = 0
        state["example"] = next(
            (
                index
                for index, (_, file) in enumerate(EXAMPLES)
                if example_path(file, state["project"]["backend"]).resolve() == Path(state["project_file"]).resolve()
            ),
            0,
        )
        state["constants_text"] = (
            json.dumps(state["project"]["tests"][0]["constants"]) if state['project']['tests'] else '[]'
        )
        state['project_json'] = json.dumps(state['project'], indent=2, ensure_ascii=False)
        if MANAGED:
            state['saved_draft'] = deepcopy({key: state[key] for key in ('project', 'code', 'project_json', 'constants_text')})
        state.update(functions_pending=True, functions_report=None, functions_query_result=None)

    def checkpoint_draft():
        if not MANAGED or 'saved_draft' not in state:
            return
        draft = {key: state[key] for key in state['saved_draft']}
        if draft != state['saved_draft']:
            path = DATA_DIR / 'recovery' / (uuid4().hex + '.json')
            write_json(path, {'path': str(state['loaded_file']), **draft})

    def validated_draft(project, root):
        temp = root / ('.cysf-check-' + uuid4().hex + '.json')
        try:
            write_json(temp, project)
            return load_project(temp)
        finally:
            temp.unlink(missing_ok=True)

    def apply_draft(project, source=None):
        root = Path(state['project_file']).resolve().parent
        if Path(state['project_file']).resolve() != state['loaded_file']:
            raise ValueError('Open the project before replacing its draft')
        project = validated_draft(project, root)
        file = confined(root, project['source']['file'])
        if source is None:
            source = file.read_text(encoding='utf-8-sig')
        if len(source.encode('utf-8')) > 2 * 1024**2:
            raise ValueError('Shader draft exceeds 2 MiB')
        stamp = state['source_stamp'] if file == state['source_file'] else digest(file)
        state.update(project=project, code=source, source_file=file, source_stamp=stamp, case_index=0,
                     constants_text=json.dumps(project['tests'][0]['constants']) if project['tests'] else '[]',
                     project_json=json.dumps(project, indent=2, ensure_ascii=False))

    def save_project():
        file = Path(state['project_file']).resolve()
        if file != state['loaded_file'] or digest(file) != state['loaded_stamp']:
            raise CyToolError('Conflict', 'The project file has changed on disk; reopen it before saving')
        project = validated_draft(state['project'], file.parent)
        source = confined(file.parent, project['source']['file'])
        code = state['code'].encode('utf-8')
        if len(code) > 2 * 1024**2:
            raise ValueError('Shader draft exceeds 2 MiB')
        if source != state['source_file'] or digest(source) != state['source_stamp']:
            raise CyToolError('Conflict', 'The shader file has changed on disk; review it before saving')
        original = source.read_bytes()
        temp = source.with_name('.cysf-save-' + uuid4().hex + '.tmp')
        try:
            temp.write_bytes(code)
            temp.replace(source)
            try:
                write_json(file, project)
            except BaseException:
                temp.write_bytes(original)
                temp.replace(source)
                raise
        finally:
            temp.unlink(missing_ok=True)
        load()

    def new_demo(destination):
        target = Path(destination).resolve()
        shutil.copytree(ROOT / 'app/demo', target)
        state['project_file'] = str(target / 'project.cysf.json')
        load()

    def load_config():
        cfg = json.loads(Path(state['config_file']).read_text(encoding='utf-8-sig'))
        if cfg['schemaVersion'] != 1:
            raise ValueError('Unknown configuration version')
        fields = dict(
            project_file=restored_project_path(cfg['project']), adapter=cfg['adapter'], conditions=cfg['conditions'],
            execution_target=int(cfg.get('execution_target', 'desktop') == 'android'),
            android_device=cfg.get('android_device', ''), strategy=list(STRATEGIES).index(cfg['strategy']),
        )
        state.update(fields)
        load()

    def refresh():
        state["report"] = report(Path(state["experiment"]))
        state["variant_index"] = min(state["variant_index"], len(state["report"]["variants"]) - 1)
        state['execution_target'] = int(
            state['report']['environment'].get('execution_target', {}).get('kind') == 'android_adb'
        )

    def config():
        return {
            "schemaVersion": 1,
            "project": saved_project_path(state["project_file"]),
            "adapter": state["adapter"],
            "conditions": state["conditions"],
            "strategy": list(STRATEGIES)[state["strategy"]],
            'execution_target': ['desktop', 'android'][state['execution_target']],
            'android_device': state['android_device'],
        }

    def save_config():
        write_json(Path(state["config_file"]), config())

    def field(key, title):
        _, state[key] = i.input_text(label(title), state[key])

    def safe(action):
        try:
            action()
            state["error"] = ""
        except Exception as exc:
            state["error"] = str(exc)
            state["log"] += traceback.format_exc() + "\n"

    def open_quest_proof():
        value = json.loads(Path(state['quest_proof']).read_text(encoding='utf-8-sig'))
        if 'validation' in value:
            value = value['validation'].get('assessment') or value['validation'].get('receipt') or value
        if not isinstance(value, dict) or not isinstance(value.get('passed'), bool):
            raise ValueError('Choose an Android proof or Material assessment with a verdict')
        state['quest_result'] = {**value, **value.get('hardware', {})}

    def adopt_material_context(value):
        variants = value['variants']
        state['unreal_variant'] = min(state['unreal_variant'], len(variants) - 1)
        shader = value['capture']['selection'].get('shader_type')
        declared_mode = {'FCysfBufferProbeCS': 2, 'FCysfTextureProbeCS': 3}.get(shader)
        if declared_mode is not None:
            state.update(quest_mode=declared_mode, quest_xr=False)
            if not args.quest_compute_plan:
                state['quest_compute_plan'] = str(
                    ROOT
                    / 'examples/unreal'
                    / ('texture-compute-plan.v1.json' if declared_mode == 3 else 'buffer-compute-plan.v1.json')
                )
        buffer_records = variants[state['unreal_variant']]['result'].get('android_texture_validations', []) or variants[
            state['unreal_variant']
        ]['result'].get('android_buffer_validations', [])
        record = next((r for r in reversed(buffer_records) if r.get('assessment')), None)
        if record:
            directory = Path(state['unreal_experiment']) / record['directory']
            if not args.quest_compute_plan:
                state['quest_compute_plan'] = str(directory / 'baseline/compute-plan.json')
            return
        records = variants[state['unreal_variant']]['result'].get('android_scene_validations', [])
        if not records:
            return
        record = next((r for r in reversed(records) if r.get('assessment')), None)
        if not record:
            return
        directory = Path(state['unreal_experiment']) / record['directory']
        request = json.loads((directory / 'request.json').read_text(encoding='utf8'))
        state.update(quest_map=request['map'], quest_material=request['material'], quest_mode=1)
        if not state['quest_probe']:
            state['quest_probe'] = request['probe']['variant']
        if not state['quest_scene_plan'] and request.get('scene_plan'):
            state['quest_scene_plan'] = str(directory / 'baseline/scene-plan.json')

    # HelloImGui rebuilds its font atlas after PostInit. Keep CyUI's font handles
    # in that atlas by using the dedicated font callback, never PostInit.
    runner.callbacks.setup_imgui_style = lambda: c.apply(state["theme"], "compact")
    runner.callbacks.load_additional_fonts = lambda: c.load_fonts(size=state["font"])
    load()
    if args.quest_proof:
        safe(open_quest_proof)
    if state["experiment"]:
        safe(refresh)
    def load_unreal():
        from cyshaderforge import unreal
        value = unreal.report(state['unreal_experiment'])
        state['unreal_report'] = value
        adopt_material_context(value)
        selected = value['capture']['selection']['shader_format']
        state['unreal_backend'] = int('VULKAN' in selected)
        state['unreal_feature_level'] = int('SM5' not in selected)
        state['unreal_variant'] = min(state['unreal_variant'], len(value['variants']) - 1)
        records = value['variants'][state['unreal_variant']]['result'].get('host_validations', [])
        if records:
            state['unreal_adapter'] = records[-1].get('requested_adapter', 0)

    def load_batch():
        from cyshaderforge.unreal_jobs import inspect as inspect_batch
        state['unreal_batch_result'] = inspect_batch(state['unreal_batch'])

    def load_scene_suite():
        from cyshaderforge.unreal_scene_suite import inspect as inspect_suite
        result = inspect_suite(state['unreal_suite'])
        state.update(
            unreal_suite_result=result,
            unreal_backend=int(result['plan']['backend'] == 'vulkan'),
            unreal_adapter=result['plan']['adapter'],
        )
        levels = {row['selection']['shader_format'].endswith('SM6') for row in result['plan']['items']}
        if len(levels) == 1:
            state['unreal_feature_level'] = int(levels.pop())

    def load_campaign():
        from cyshaderforge.unreal_android_campaign import inspect as inspect_campaign
        state['quest_campaign_result'] = inspect_campaign(state['quest_campaign'])

    loaders = {
        'project': load, 'experiment': refresh, 'unreal_experiment': load_unreal,
        'unreal_batch': load_batch, 'scene_suite': load_scene_suite,
        'quest_proof': open_quest_proof, 'quest_campaign': load_campaign,
    }
    for document in ('unreal_experiment', 'unreal_batch', 'scene_suite', 'quest_campaign'):
        if state[DOCUMENTS[document][0]]:
            safe(loaders[document])
    if args.quest_campaign and args.quest_show_campaign_preview:
        from cyshaderforge.unreal_android_campaign import preview
        safe(lambda: state.update(quest_campaign_preview=preview(state['quest_campaign'])))
    with create_runtime(args.data_dir, memory_dir=memory.root, function_index_dir=args.function_index_dir) as runtime:
        actor = local_actor(runtime)
        session = runtime.create_session(actor, temporary=False)["sessionId"]
        assistant = ChatPanel(runtime, actor, args.mcp_clients, args.unreal_mcp_config)
        endpoint = ''

        def owned_path(path):
            path = Path(path).expanduser().resolve()
            with runtime.condition:
                runtime.check_path(actor, path)
            return str(path)

        def revision():
            draft = [state['project_file'], state['project'], state['code']]
            return hashlib.sha256(json.dumps(draft, sort_keys=True).encode('utf-8')).hexdigest()

        def check_revision(expected):
            if revision() != expected:
                raise CyToolError('Conflict', 'The draft changed; read desktop_state and review the current draft')

        def desktop_state(_):
            fields = {key: CHOICE_FIELDS[key][state[key]] if key in CHOICE_FIELDS else state[key] for key in FIELDS}
            fields.update(strategy=list(STRATEGIES)[state['strategy']], unreal_job_ids=sorted(state['unreal_job_ids']))
            try:
                fields['quest_campaign_rows'] = json.loads(state['quest_campaign_rows'])
            except ValueError:
                fields['quest_campaign_rows'] = None
            return {
                'view': state['view'],
                'requested_view': state['focus'],
                'documents': {name: state[key] for name, (key, _) in DOCUMENTS.items()},
                'revision': revision(),
                'fields': deepcopy(fields),
                'preferences': {key: state[key] for key in ('lang', 'theme', 'font')},
                'job': state['job']['jobId'] if state['job'] else None,
                'sections': list(CONTENTS),
            }

        def focus(view):
            state['focus'] = view
            return {'view': view}

        def open_document(data):
            kind = data['document']
            field_name, view = DOCUMENTS[kind]
            previous = state.copy()
            state[field_name] = owned_path(data['path'])
            try:
                loaders[kind]()
            except Exception:
                state.clear()
                state.update(previous)
                raise
            if data.get('focus', True):
                focus(view)
            return {'document': kind, 'path': state[field_name]}

        def create_demo(data):
            new_demo(owned_path(data['destination']))
            return {'project': state['project_file'], **focus('project')}

        def update_fields(data):
            values = data['fields'].copy()
            for key in values.keys() & FILE_FIELDS:
                if values[key]:
                    values[key] = owned_path(values[key])
            for key in values.keys() & CHOICE_FIELDS.keys():
                values[key] = CHOICE_FIELDS[key].index(values[key])
            if 'strategy' in values:
                values['strategy'] = list(STRATEGIES).index(values['strategy'])
            if 'quest_campaign_rows' in values:
                values['quest_campaign_rows'] = json.dumps(values['quest_campaign_rows'], ensure_ascii=False, indent=2)
            if 'unreal_job_ids' in values:
                values['unreal_job_ids'] = set(values['unreal_job_ids'])
            if any(key in values for key in ('execution_target', 'android_device', 'adapter')):
                state.update(adapters=[], capabilities=None)
            state.update(values)
            return {'updated': list(values)}

        def select_desktop(data):
            updates = {}
            choices = (
                ('experiment', 'variant_index', (state['report'] or {}).get('variants', [])),
                ('unreal_experiment', 'unreal_variant', (state['unreal_report'] or {}).get('variants', [])),
                ('test_case', 'case_index', state['project']['tests']),
            )
            for key, index, rows in choices:
                if key in data:
                    match = next((n for n, row in enumerate(rows) if row['id'] == data[key]), None)
                    if match is None:
                        raise CyToolError('NotFound', f'Selection unavailable in {key}')
                    updates[index] = match
            if 'memory' in data:
                if data['memory'] >= len(state['memory_result']['matches']):
                    raise CyToolError('NotFound', 'Transformation memory selection unavailable')
                updates['memory_selected'] = data['memory']
            state.update(updates)
            if 'case_index' in updates:
                state['constants_text'] = json.dumps(state['project']['tests'][state['case_index']]['constants'])
            return deepcopy(data)

        def edit_project(data):
            check_revision(data['revision'])
            apply_draft(data.get('project', state['project']), data.get('source', state['code'] if 'project' not in data else None))
            return {'project': state['project_file'], 'revision': revision()}

        def commit_project(data):
            check_revision(data['revision'])
            save_project()
            return {'project': state['project_file'], 'revision': revision()}

        def preferences(data):
            if 'language' in data:
                state['lang'] = data['language']
                c.set_locale(state['lang'])
            if 'theme' in data:
                state['theme'] = data['theme']
                c.set_theme(state['theme'])
            if 'font' in data:
                state['font'] = data['font']
                i.get_style().font_scale_main = state['font'] / 17.0
            result = {key: state[key] for key in ('lang', 'theme', 'font')}
            if data.get('save'):
                write_json(settings, {**prefs, **result})
            return result

        def configuration(data):
            previous = state.copy()
            state['config_file'] = owned_path(data['path'])
            try:
                if data['action'] == 'load':
                    load_config()
                    owned_path(state['project_file'])
                else:
                    save_config()
            except Exception:
                state.clear()
                state.update(previous)
                raise
            return {'path': state['config_file'], 'configuration': config()}

        def refresh_panel(data):
            panel = data['panel']
            if panel == 'memory':
                state['memory_result'] = memory.search(state['memory_query'], limit=50)
                state['memory_selected'] = 0
            else:
                loaders[panel]()
            return {'panel': panel}

        def present_job(data):
            if state['job'] and state['job']['state'] not in TERMINAL:
                raise CyToolError('Busy', 'The window is displaying an active job')
            row = runtime.get_job(actor, data['job_id'])
            if row.get('artifactsDeleted') or row['operationId'].startswith('desktop_'):
                raise CyToolError('NotFound', 'This job has no displayable business result')
            state['job'], state['completed'] = row, ''
            return {'job_id': row['jobId'], 'state': row['state']}

        def list_desktop_jobs(_):
            return {'jobs': [{key: row[key] for key in ('jobId', 'operationId', 'state')}
                             for row in sorted(runtime.list_jobs(actor), key=lambda row: row.get('createdAt', ''), reverse=True)[:50]]}

        def run_desktop(data, caller):
            if state['job'] and runtime.get_job(actor, state['job']['jobId'])['state'] not in TERMINAL:
                raise CyToolError('Busy', 'The window is displaying an active job')
            name = data['operation']
            operation = runtime.operation(name)
            if operation.get('execution') == 'desktop':
                raise CyToolError('InvalidParameters', 'Call desktop actions directly')
            unreal = name.startswith('unreal_')
            current_report = state['unreal_report'] if unreal else state['report']
            variant = state['unreal_variant'] if unreal else state['variant_index']
            defaults = {
                'project': state['project_file'], 'experiment': state['unreal_experiment'] if unreal else state['experiment'],
                'adapter': state['unreal_adapter'] if unreal else state['adapter'],
                'backend': CHOICE_FIELDS['unreal_backend'][state['unreal_backend']] if unreal else state['saved_backend'],
                'execution_target': CHOICE_FIELDS['execution_target'][state['execution_target']],
                'android_device': state['android_device'], 'conditions': state['conditions'],
                'engine_root': state['unreal_engine'], 'host_project': state['unreal_host'],
                'capture': state['unreal_capture'], 'scene': state['unreal_scene'], 'batch': state['unreal_batch'],
                'suite': state['unreal_suite'], 'campaign': state['quest_campaign'],
                'feature_level': CHOICE_FIELDS['unreal_feature_level'][state['unreal_feature_level']],
            }
            if current_report and current_report['variants']:
                defaults['variant'] = current_report['variants'][min(variant, len(current_report['variants']) - 1)]['id']
            explicit = data.get('arguments', {})
            params = {key: value for key, value in defaults.items() if key in operation['inputSchema']['properties']
                      and value != ''}
            params.update(explicit)
            if name in ('compile', 'run') and 'project' not in explicit and state['saved_backend'] != state['project']['backend']:
                raise CyToolError('Conflict', 'Save the backend selection before starting the operation')
            if name == 'optimize' and params.get('url') and params['url'] != os.getenv('CYSF_LLM_URL', 'http://127.0.0.1:11434/v1'):
                raise CyToolError('AccessDenied', 'Use the optimization endpoint configured by the user')
            submit(name, params, caller=caller)
            return {key: state['job'][key] for key in ('jobId', 'operationId', 'state')}

        def cancel_desktop_job(data):
            job_id = data.get('job_id') or (state['job'] and state['job']['jobId'])
            if not job_id:
                raise CyToolError('NotFound', 'There is no selected job to cancel')
            row = runtime.cancel(actor, job_id)
            return {'job_id': job_id, 'state': row['state']}

        desktop_handlers = {
            'desktop_state': desktop_state,
            'desktop_read': lambda data: {'section': data['section'], 'value': deepcopy(state[CONTENTS[data['section']]])},
            'desktop_focus': lambda data: focus(data['view']),
            'desktop_open': open_document,
            'desktop_new_demo': create_demo,
            'desktop_update': update_fields,
            'desktop_select': select_desktop,
            'desktop_project_draft': edit_project,
            'desktop_save_project': commit_project,
            'desktop_preferences': preferences,
            'desktop_configuration': configuration,
            'desktop_refresh': refresh_panel,
            'desktop_present_job': present_job,
            'desktop_list_jobs': list_desktop_jobs,
            'desktop_cancel_job': cancel_desktop_job,
        }
        desktop = DesktopActions(actor, {
            name: (lambda data, _caller, handler=handler: handler(data))
            for name, handler in desktop_handlers.items()
        } | {'desktop_run': run_desktop})
        runtime.desktop_actions = desktop
        profile = select_profile(runtime, args.mcp_profile, prefs.get('mcp_profile'))
        if args.mcp_port is not None:
            port = listen_local(runtime, args.mcp_port, profile, actor)
            endpoint = f'http://127.0.0.1:{port}/mcp'
        if args.mcp_profile:
            save_profile(runtime, profile)

        def submit(op, params, *, caller=actor):
            if op in ('candidate', 'propose', 'unreal_propose') and state['transformation_file']:
                params['transformation'] = json.loads(
                    Path(state['transformation_file']).read_text(encoding='utf-8-sig')
                )
            if state["autosave"]:
                save_config()
            state["job"] = runtime.submit(caller, session, op, params)
            state["error"] = ""
            state["log"] += f"{op}: {state['job']['jobId']}\n"

        def gpu():
            return {
                "adapter": state["adapter"],
                "backend": "auto",
                'execution_target': ['desktop', 'android'][state['execution_target']],
                'android_device': state['android_device'],
            }

        def draw_functions(active):
            c.text_dim('Analyse des sources enregistrées : doublons, renommages, ressemblances et sites d’appel.')
            i.begin_disabled(active)
            if c.button('Analyser le HLSL enregistré'):
                safe(lambda: submit('functions_scan', {'sources': [str(Path(state['project_file']).resolve())]}))
            if state['unreal_report']:
                i.same_line()
                if c.button('Analyser la capture Unreal'):

                    def scan_unreal():
                        with History(Path(state['unreal_experiment']), writable=False) as history:
                            path = history.source_dir(history.setting('selected')) / 'source.hlsl'
                        submit('functions_scan', {'sources': [str(path)]})

                    safe(scan_unreal)
            _, state['functions_query'] = i.input_text('Nom ou empreinte##function', state['functions_query'])
            i.same_line()
            if c.button('Rechercher les fonctions'):
                safe(lambda: submit('functions_query', {'query': state['functions_query'], 'limit': 20}))
            i.end_disabled()
            analysis = state['functions_report']
            if analysis:
                c.text_dim(
                    f"{analysis['function_definitions']} définitions | {analysis['unique_exact_functions']} fonctions distinctes | {analysis['cached_files']} fichier(s) déjà indexé(s)"
                )
                for title, key in [
                    ('Fonctions identiques', 'exact_groups'),
                    ('Fonctions renommées', 'renamed_groups'),
                    ('Fonctions proches', 'similar_pairs'),
                    ('Appels répétés', 'repeated_calls'),
                ]:
                    if c.begin_section(title, True):
                        if not analysis[key]:
                            c.text_dim('Aucune correspondance dans cette analyse.')
                        for row_index, row in enumerate(analysis[key][:5]):
                            if key == 'exact_groups':
                                i.text_unformatted(
                                    row['name']
                                    + ' — '
                                    + str(row['occurrences'])
                                    + ' occurrences dans '
                                    + str(row['sources'])
                                    + ' sources'
                                )
                                query = row['function_id']
                                name = row['name']
                            elif key == 'renamed_groups':
                                names = ', '.join(g['name'] for g in row['examples'])
                                i.text_wrapped(
                                    str(row['variants'])
                                    + ' versions renommées, '
                                    + str(row['occurrences'])
                                    + ' occurrences : '
                                    + names
                                    + ('…' if row['variants'] > 5 else '')
                                )
                                query = row['renamed_id']
                                name = row['examples'][0]['name']
                            elif key == 'similar_pairs':
                                i.text_unformatted(
                                    row['a_name']
                                    + ' / '
                                    + row['b_name']
                                    + ' — ressemblance '
                                    + str(round(row['score'] * 100, 1))
                                    + ' %'
                                )
                                query = row['a']
                                name = row['a_name']
                            else:
                                i.text_unformatted(
                                    row['callee'] + ' — ' + str(row['static_call_sites']) + ' sites d’appel statiques'
                                )
                                query = row['callee']
                                name = query
                            i.begin_disabled(active)
                            if c.button('Voir les occurrences##' + key + str(row_index) + query):
                                state['functions_query'] = name
                                safe(lambda query=query: submit('functions_query', {'query': query, 'limit': 50}))
                            i.end_disabled()
                        if len(analysis[key]) > 5:
                            c.text_dim('Aperçu de 5 groupes ; utilisez la recherche pour examiner une fonction.')
                        c.end_section()
                if analysis.get('warnings') and c.begin_section('Diagnostics de lecture', False):
                    for warning in analysis['warnings']:
                        i.text_wrapped(warning['file'] + ': ' + warning['message'])
                    c.end_section()
            result = state['functions_query_result']
            if result:
                for group in result['groups']:
                    if i.tree_node(
                        group['name'] + ' | ' + str(group['occurrences']) + ' occurrence(s)##' + group['function_id']
                    ):
                        for location in group['locations']:
                            i.text_unformatted(location['file'] + ':' + str(location['line']))
                        i.text_wrapped('Renommées : ' + ', '.join(g['name'] for g in group['renamed_matches']))
                        i.text_wrapped(
                            'Proches : '
                            + ', '.join(
                                m['group']['name'] + ' ' + str(round(m['score'] * 100, 1)) + '%'
                                for m in group['similar_matches']
                            )
                        )
                        i.text_wrapped('Sites d’appel : ' + json.dumps(group['callers'], ensure_ascii=False))
                        i.tree_pop()
            c.text_faint(
                'Une correspondance sert à retrouver du code et des essais ; elle ne valide aucune substitution ni aucun gain.'
            )

        def draw_project(active):
            nonlocal diff_key
            i.begin_disabled(active)
            examples = EXAMPLES
            changed, state['example'] = i.combo(label('Example project'), state['example'], [x[0] for x in examples])
            if changed:

                def example():
                    state['project_file'] = str(
                        example_path(examples[state['example']][1], state['project']['backend'])
                    )
                    load()

                safe(example)
            field("project_file", "Project file")
            i.same_line()
            if c.button(label("Open project")):
                safe(load)
            field("new_dir", "New project directory")
            i.same_line()
            if c.button(label("New demo project")):

                safe(lambda: new_demo(state["new_dir"]))
            if c.begin_properties("execution"):
                c.property(c.tr('Execution target'))
                changed, state['execution_target'] = i.combo(
                    '##target', state['execution_target'], ['Windows PC', 'Android / Meta Quest (ADB)']
                )
                if changed:
                    state['adapters'] = []
                    state['capabilities'] = None
                if state['execution_target']:
                    c.property(c.tr('ADB device (optional)'))
                    _, state['android_device'] = i.input_text('##adb', state['android_device'])
                c.property(c.tr("Backend"))
                changed, index = i.combo(
                    "##backend",
                    ("d3d12", "vulkan").index(state["project"]["backend"]),
                    ["DirectX 12", "Vulkan 1.2 / SPIR-V"],
                )
                if changed:
                    state["project"]["backend"] = ("d3d12", "vulkan")[index]
                    state["adapters"] = []
                c.property(c.tr("Adapter index"))
                _, state["adapter"] = i.input_int("##adapter", state["adapter"])
                state["adapter"] = max(0, state["adapter"])
                c.property(c.tr("Conditions"))
                _, state["conditions"] = i.input_text("##conditions", state["conditions"])
                c.end_properties()
            if state['execution_target']:
                c.text_dim(
                    'Android: Vulkan compute / raster / ADB. Device features apply; Unreal/XR uses its own host workflow.'
                )
            if c.button(label("Discover GPUs")):
                safe(lambda: submit("devices", {**gpu(), "backend": state["project"]["backend"]}))
            for adapter in state["adapters"]:
                i.text_unformatted(
                    f"{adapter['index']}: {adapter['name']} | {adapter.get('device_type', '')} | {adapter['driver_version']}"
                )
            backend_changed = state["saved_backend"] != state["project"]["backend"]
            if backend_changed:
                c.callout("warning", c.tr("Save the backend choice before running a new experiment."))
            c.text_dim(
                c.tr('Shader stage')
                + ': '
                + state['project']['source']['profile']
                + (' / raster pipeline' if graphics(state['project']) else '')
            )
            mesh_groups = state['project'].get('pipeline', {}).get('draw', {}).get('mesh_groups')
            if mesh_groups is not None:
                c.text_dim('Mesh / amplification | groupes API : ' + str(mesh_groups))
                c.text_faint('Groupes, ressources et étapes liées : configuration JSON avancée.')
            i.begin_disabled(backend_changed)
            if c.button(label('Compile only')):
                safe(lambda: submit('compile', {'project': str(Path(state['project_file']).resolve()), **gpu()}))
            i.end_disabled()
            c.text_faint(c.tr('Compilation does not validate outputs or measure a gain.'))
            i.begin_disabled(backend_changed or compile_only(state['project']))
            if c.primary_button(label("Run reference")):
                safe(
                    lambda: submit(
                        "run",
                        {
                            "project": str(Path(state["project_file"]).resolve()),
                            "conditions": state["conditions"],
                            **gpu(),
                        },
                    )
                )
            i.end_disabled()
            i.same_line()
            if c.button(label("Save source and tests")):

                safe(save_project)
            c.text_faint(c.tr("Save the project before measuring edited source or tests."))
            c.section_title(c.tr("Shader source"))
            changed, code = i.input_text_multiline("##source", state["code"], c.dp2(-1, 230))
            if changed:
                state["code"] = code
            if state['functions_report']:
                r = state['functions_report']
                c.text_dim(
                    f"Fonctions HLSL : {r['function_definitions']} définitions, {len(r['exact_groups'])} groupe(s) identique(s), {len(r['renamed_groups'])} renommé(s), {len(r['similar_pairs'])} paire(s) proche(s). Détails dans Fonctions HLSL."
                )
            project = state["project"]
            if project.get('pipeline', {}).get('type') == 'compute_sequence':
                i.text_wrapped(
                    ' → '.join(p['name'] for p in project['pipeline']['passes'])
                    + ' | source sélectionnée : '
                    + project['pipeline']['selected_pass']
                )
            if project.get('pipeline', {}).get('type') == 'raytracing':
                i.text_wrapped(
                    'Pipeline ray tracing | source : '
                    + project['pipeline'].get('selected_shader', project['source']['stage'])
                    + ' / '
                    + project['source']['stage']
                    + ' | '
                    + ', '.join(project['pipeline'].get('shaders', project['pipeline'].get('stages', {})))
                )
                if project['pipeline'].get('tables'):
                    t = project['pipeline']['tables']
                    i.text_wrapped(
                        f"Shader tables : {len(t['hit'])} hit, {len(t['miss'])} miss, {len(t['callable'])} callable | constantes locales : {project['pipeline'].get('local_constants', {}).get('count', 0) * 4} octets"
                    )
            if not project['tests']:
                c.text_dim(c.tr('No execution tests in this compile-only project.'))
            if project['tests'] and c.begin_section(label("Test cases")):
                changed, state["case_index"] = i.combo(
                    "##case", state["case_index"], [v["id"] for v in project["tests"]]
                )
                case = project["tests"][state["case_index"]]
                if changed:
                    state["constants_text"] = json.dumps(case["constants"])
                i.text_unformatted(f"{case['id']}   count={case['count']}   constants={case['constants']}")
                if c.begin_properties("tests"):
                    c.property(c.tr("Count"))
                    changed, count = i.input_int("##count", case["count"])
                    if changed:
                        case["count"] = count
                    c.property(c.tr("Constants (JSON)"))
                    _, state["constants_text"] = i.input_text("##constants", state["constants_text"])
                    c.property(c.tr("Absolute tolerance"))
                    changed, tolerance = i.input_double("##abs", project["comparison"]["absolute"])
                    if changed:
                        project["comparison"]["absolute"] = tolerance
                    c.property(c.tr("Relative tolerance"))
                    changed, tolerance = i.input_double("##rel", project["comparison"]["relative"])
                    if changed:
                        project["comparison"]["relative"] = tolerance
                    c.property("Warmup")
                    changed, warmup = i.input_int("##warmup", project["benchmark"]["warmup"])
                    if changed:
                        project["benchmark"]["warmup"] = warmup
                    c.property("Repetitions")
                    changed, repetitions = i.input_int("##reps", project["benchmark"]["repetitions"])
                    if changed:
                        project["benchmark"]["repetitions"] = repetitions
                    c.end_properties()
                if c.button(label("Apply constants")):

                    def constants():
                        values = json.loads(state["constants_text"])
                        if (
                            not isinstance(values, list)
                            or len(values) > 32
                            or any(type(v) is not int or not 0 <= v <= 0xFFFFFFFF for v in values)
                        ):
                            raise ValueError("Constants require an array of at most 32 uint32 values")
                        case["constants"] = values

                    safe(constants)
                for name, fixture in case["buffers"].items():
                    if "file" in fixture:
                        _, fixture["file"] = i.input_text(
                            label("Input file") + " / " + name + "##input", fixture["file"]
                        )
                for name, file in case.get("expected", {}).items():
                    _, case["expected"][name] = i.input_text(label("Expected file") + " / " + name + "##expected", file)
                i.text_wrapped(json.dumps(case, ensure_ascii=False))
                c.end_section()
            if c.begin_section(label("Include dependencies and resources"), False):
                i.text_wrapped(
                    json.dumps(
                        {
                            "source": project["source"],
                            "resources": project["resources"],
                            "constraints": project["constraints"],
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
                c.end_section()
            if c.begin_section(label('Advanced project JSON'), False):
                _, state['project_json'] = i.input_text_multiline(
                    '##project_json', state['project_json'], c.dp2(-1, 340)
                )
                if c.button(label('Apply project JSON')):

                    safe(lambda: apply_draft(json.loads(state['project_json'])))
                c.end_section()
            if state['compilation'] and c.begin_section(label('Compilation result'), False):
                i.text_wrapped(state['compilation'])
                c.end_section()
            i.end_disabled()

        def draw_variants(active):
            nonlocal diff_key
            field("experiment", "Experiment directory")
            i.same_line()
            if c.button(label("Open experiment")):
                safe(refresh)
            if not state["report"]:
                c.empty_state(c.tr("No experiment"), c.tr("Run a reference or open a saved experiment."))
                return
            r = state["report"]
            variants = r["variants"]
            c.text_dim(
                r["project"]["backend"]
                + " | "
                + r["environment"]["hardware"]["name"]
                + " | "
                + str(r["environment"]["hardware"]["driver_version"])
            )
            c.text_faint("Configuration: " + r["configuration_id"][:20])
            if i.begin_table(
                "variants", 4, i.TableFlags_.borders | i.TableFlags_.row_bg | i.TableFlags_.scroll_y, c.dp2(0, 145)
            ):
                for title in ("Variant", "Parent", "Status", "Reason"):
                    i.table_setup_column(title)
                i.table_headers_row()
                for index, v in enumerate(variants):
                    i.table_next_row()
                    i.table_set_column_index(0)
                    clicked, _ = i.selectable(
                        v["id"] + (" *" if v["id"] == r["selected"] else ""), index == state["variant_index"]
                    )
                    if clicked:
                        state["variant_index"] = index
                    for col, value in enumerate((v["parent"] or "—", v["status"], v["reason"]), 1):
                        i.table_set_column_index(col)
                        i.text_unformatted(value[:120])
                i.end_table()
            v = variants[state["variant_index"]]
            i.begin_disabled(active or v["status"] not in VALID)
            if c.button(label("Select as parent")):
                safe(lambda: submit("select", {"experiment": state["experiment"], "variant": v["id"]}))
            field("export", "Export directory")
            i.same_line()
            if c.primary_button(label("Export selected")):
                safe(
                    lambda: submit(
                        "export",
                        {"experiment": state["experiment"], "variant": v["id"], "destination": state["export"]},
                    )
                )
            i.end_disabled()
            if c.begin_section(label("Validation / measurements")):
                c.callout("warning" if v["status"] != "valid_improved" else "success", v["reason"])
                for case, b in v["result"].get("benchmarks", {}).items():
                    if b.get('binary_identical'):
                        i.text_unformatted(f'{case}: binaires identiques ; gain exclu du classement')
                    elif 'speedup' in b and b['speedup'] is None:
                        i.text_unformatted(f'{case}: timestamps sous la résolution mesurable ; gain indéterminé')
                    elif "speedup" in b:
                        i.text_unformatted(
                            f"{case}: {b['speedup']:.3f}x  gain={100 * b['gain_fraction']:.2f}%  unstable={b['unstable']}"
                        )
                    elif b.get('under_resolution'):
                        i.text_unformatted(f"{case}: median={b['median_us']:.3f} us ; sous la résolution mesurable")
                    else:
                        i.text_unformatted(f"{case}: median={b['median_us']:.3f} us  CV={b['cv']:.3f}")
                    if b.get('rounds'):
                        reference = ', '.join(f"{r['baseline']['median_us']:.3f}" for r in b['rounds'])
                        candidate = ', '.join(f"{r['candidate']['median_us']:.3f}" for r in b['rounds'])
                        i.text_wrapped(
                            f"Médianes GPU par tour (us) : référence [{reference}] ; variante [{candidate}] ; instable={b['unstable']}"
                        )
                c.text_dim(
                    c.tr(
                        "The selected variant is correct only on the listed test cases. Performance belongs to this hardware configuration."
                    )
                )
                for case, check in v["result"].get("validation", {}).items():
                    if i.tree_node(f"{case}: {'PASS' if check['passed'] else 'FAIL'}"):
                        i.text_wrapped(json.dumps(check, indent=2, ensure_ascii=False))
                        i.tree_pop()
                c.end_section()
            if c.begin_section(label("Source comparison")):
                key = (state["experiment"], v["id"])
                if key != diff_key:
                    with History(Path(state["experiment"]), writable=False) as history:
                        source = r["project"]["source"]["file"]
                        before = (history.source_dir(v["parent"] or r["baseline"]) / source).read_text(encoding="utf-8")
                        after = (history.source_dir(v["id"]) / source).read_text(encoding="utf-8")
                    diff.set_texts(before, after, "cpp")
                    diff_key = key
                diff_viewer("source_diff", diff_state, diff, c.dp2(0, 280))
                c.end_section()

        def draw_agent(active):
            if endpoint:
                c.text_dim(f'{endpoint} · {profile}')
            c.callout(
                "info",
                c.tr(
                    "Use CyMCPSDK to request context, propose a transformation and inspect the result. No model is required in this application."
                ),
            )
            field("experiment", "Experiment directory")
            _, state["strategy"] = i.combo(label("Strategy"), state["strategy"], list(STRATEGIES))
            i.begin_disabled(active)
            if c.button(label("Prepare context")):
                safe(
                    lambda: submit(
                        "prepare", {"experiment": state["experiment"], "strategy": list(STRATEGIES)[state["strategy"]]}
                    )
                )
            i.same_line()
            if c.button(label("Copy context")):
                i.set_clipboard_text(state["prompt"])
            field("provider", "Provider")
            field("model", "Model")
            field("changes", "Changes")
            field('transformation_file', 'Recette JSON (optionnelle)')
            _, state["proposal"] = i.input_text_multiline(
                label("Complete candidate HLSL"), state["proposal"], c.dp2(-1, 300)
            )
            if c.primary_button(label("Submit proposal")):
                safe(
                    lambda: submit(
                        "propose",
                        {
                            "experiment": state["experiment"],
                            "code": state["proposal"],
                            "provider": state["provider"],
                            "model": state["model"],
                            "strategy": list(STRATEGIES)[state["strategy"]],
                            "changes": state["changes"],
                            **gpu(),
                        },
                    )
                )
            i.end_disabled()

        def draw_memory(active):
            c.callout(
                'info',
                'Mémoire locale : recettes, préconditions et preuves. Le score augmente avec les gains stables distincts ; les échecs comptent aussi. Une compilation seule ne prouve aucun gain.',
            )
            c.text_dim(str(memory.root / 'memory.json'))
            field('memory_query', 'Rechercher une transformation')
            i.begin_disabled(active)
            if c.button('Rechercher / actualiser'):
                safe(
                    lambda: state.update(
                        memory_result=memory.search(state['memory_query'], limit=50), memory_selected=0
                    )
                )
            i.end_disabled()
            matches = state['memory_result']['matches']
            if i.begin_table('memory_patterns', 4, i.TableFlags_.borders | i.TableFlags_.row_bg):
                for title in ('Recette', 'Score / 100', 'Gains / échecs', 'Observations'):
                    i.table_setup_column(title)
                i.table_headers_row()
                for index, row in enumerate(matches):
                    s = row['statistics']
                    i.table_next_row()
                    i.table_set_column_index(0)
                    clicked, _ = i.selectable(row['definition']['title'], index == state['memory_selected'])
                    if clicked:
                        state['memory_selected'] = index
                    for col, value in enumerate(
                        (str(s['score']), f"{s['wins']} / {s['failures']}", str(s['observations'])), 1
                    ):
                        i.table_set_column_index(col)
                        c.text_dim(value)
                i.end_table()
            if matches:
                row = matches[min(state['memory_selected'], len(matches) - 1)]
                c.heading(row['definition']['title'], 2)
                i.text_wrapped(row['definition']['recipe'])
                for condition in row['definition']['preconditions']:
                    i.text_wrapped('• ' + condition)
                if i.begin_table('memory_configurations', 5, i.TableFlags_.borders | i.TableFlags_.row_bg):
                    for title in ('GPU / Contexte', 'Backend', 'Pilote', 'Score / 100', 'Gains / échecs'):
                        i.table_setup_column(title)
                    i.table_headers_row()
                    for config in row['configurations']:
                        ctx = config['context']
                        hardware = ctx.get('environment', {}).get('hardware', {})
                        s = config['statistics']
                        values = (
                            hardware.get('name') or ctx['engine_version'],
                            ctx['backend'],
                            str(hardware.get('driver_version', 'Non mesuré')),
                            str(s['score']),
                            f"{s['wins']} / {s['failures']}",
                        )
                        i.table_next_row()
                        for col, value in enumerate(values):
                            i.table_set_column_index(col)
                            c.text_dim(value)
                    i.end_table()
                if c.begin_section('Provenance et exemples', False):
                    i.input_text_multiline(
                        '##memory_details',
                        json.dumps(row, indent=2, ensure_ascii=False),
                        c.dp2(-1, 220),
                        i.InputTextFlags_.read_only,
                    )
                    c.end_section()
                if c.button('Copier la recette / preuves'):
                    i.set_clipboard_text(json.dumps(row, indent=2, ensure_ascii=False))
            field('memory_export', 'Dossier du jeu de données')
            i.begin_disabled(active)
            if c.button('Exporter JSONL pour entraînement'):
                safe(lambda: submit('memory_export', {'destination': state['memory_export']}))
            i.end_disabled()

        def draw_unreal(active):
            nonlocal diff_key
            from cyshaderforge import unreal

            c.callout(
                'info',
                'Unreal : scènes D3D12 vérifiées sous UE 5.5 sur NVIDIA et AMD intégré. Plugin chargé et compilations Global vérifiées sous UE 5.6–5.8. Les autres scènes et plateformes exigent leurs propres validations ; aucun gain déduit de la compilation.',
            )
            field('unreal_engine', 'Installation Unreal')
            field('unreal_host', 'Projet hôte .uproject')
            _, state['unreal_backend'] = i.combo('RHI Unreal', state['unreal_backend'], ['D3D12', 'Vulkan'])
            if state['unreal_backend'] == 1:
                _, state['unreal_feature_level'] = i.combo(
                    'Niveau Vulkan', state['unreal_feature_level'], ['SM5', 'SM6']
                )
                c.callout(
                    'info',
                    'Unreal / Vulkan SM5 et SM6 : matériau UI isolé, pixel et vertex non instancié vérifiés sous UE 5.5.4 sur RTX 3090 et AMD intégré. Les autres scènes et permutations exigent leurs propres validations. Aucun gain mesuré dans ce contrôle.',
                )
            _, state['unreal_adapter'] = i.input_int('Adaptateur Unreal', state['unreal_adapter'])
            state['unreal_adapter'] = max(0, state['unreal_adapter'])
            if c.begin_section('Scènes du projet', state['unreal_report'] is None):
                i.begin_disabled(active)
                _, state['unreal_scene_kind'] = i.combo(
                    'Matériau de démonstration',
                    state['unreal_scene_kind'],
                    [
                        'Surface non éclairée',
                        'Surface éclairée',
                        'Post-traitement',
                        'Post-traitement avec UV interpolées',
                    ],
                )
                if c.button('Créer la scène de démonstration (matériau et Static Mesh)'):
                    safe(
                        lambda: submit(
                            'unreal_scene_fixture',
                            {
                                'kind': ['surface', 'lit', 'post_process', 'post_process_uv'][
                                    state['unreal_scene_kind']
                                ],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                'feature_level': 'sm6'
                                if state['unreal_backend'] == 0
                                else ['sm5', 'sm6'][state['unreal_feature_level']],
                            },
                        )
                    )
                field('unreal_scene_plan', 'Plan de capture de scène ou matériau UI (JSON)')
                if c.button('Capturer la scène du projet'):
                    safe(
                        lambda: submit(
                            'unreal_scene_capture',
                            {
                                'plan': json.loads(Path(state['unreal_scene_plan']).read_text(encoding='utf-8-sig')),
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                'feature_level': 'sm6'
                                if state['unreal_backend'] == 0
                                else ['sm5', 'sm6'][state['unreal_feature_level']],
                            },
                        )
                    )
                i.end_disabled()
                if state['unreal_scene']:
                    c.text_dim('Scène conservée : ' + state['unreal_scene'])
                c.text_dim(
                    'Le profil ui_material teste un SImage Slate aux dimensions, teintes et temps déclarés. Pour isoler le matériau sans charger la carte : examples/unreal/ui-material-only-plan.v1.json ; pour inclure la carte : ui-material-scene-plan.v1.json.'
                )
                c.end_section()
            if c.begin_section('Captures et catalogue Unreal', state['unreal_report'] is None):
                i.begin_disabled(active)
                if c.button('Cataloguer les shaders'):
                    safe(
                        lambda: submit(
                            'unreal_capture',
                            {
                                'kind': 'catalog',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                            },
                        )
                    )
                field('unreal_shader_type', 'Type de shader Unreal')
                field('unreal_shader_format', 'Format cible explicite (optionnel)')
                target_format = state['unreal_shader_format'] or (
                    'PCD3D_SM6'
                    if state['unreal_backend'] == 0
                    else 'SF_VULKAN_' + ['SM5', 'SM6'][state['unreal_feature_level']]
                )
                c.text_dim('Capture Global sans GPU : ' + target_format)
                field('unreal_vf', 'Vertex factory (optionnelle)')
                _, state['unreal_permutation'] = i.input_int('Permutation Unreal', state['unreal_permutation'])
                state['unreal_permutation'] = max(0, state['unreal_permutation'])
                if c.button('Capturer le Global Shader'):
                    safe(
                        lambda: submit(
                            'unreal_capture',
                            {
                                'kind': 'global',
                                'shader_type': state['unreal_shader_type'],
                                'permutation': state['unreal_permutation'],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'feature_level': ['sm5', 'sm6'][state['unreal_feature_level']]
                                if state['unreal_backend'] == 1
                                else 'sm6',
                                'adapter': state['unreal_adapter'],
                                'shader_format': target_format,
                            },
                        )
                    )
                if c.button('Ajouter à la sélection ciblée'):
                    choice = {
                        'shader_type': state['unreal_shader_type'],
                        'permutation': state['unreal_permutation'],
                        'shader_format': target_format,
                    }
                    if choice not in state['unreal_selections'] and len(state['unreal_selections']) < 64:
                        state['unreal_selections'].append(choice)
                if state['unreal_selections']:
                    c.text_dim(f"{len(state['unreal_selections'])} sélections explicites (maximum 64)")
                    for choice in state['unreal_selections']:
                        c.text_dim(f"{choice['shader_type']} / P{choice['permutation']} / {choice['shader_format']}")
                    if c.button('Capturer la sélection sans GPU'):
                        safe(
                            lambda: submit(
                                'unreal_capture_set',
                                {
                                    'selections': list(state['unreal_selections']),
                                    'engine_root': state['unreal_engine'],
                                    'host_project': state['unreal_host'],
                                },
                            )
                        )
                    if c.button('Vider la sélection'):
                        state['unreal_selections'] = []
                field('unreal_material', 'Matériau Unreal (chemin asset)')
                if c.button('Préparer le matériau contrôlé de démonstration'):
                    state['unreal_shader_type'] = 'FCysfMaterialPreviewPS'
                    safe(
                        lambda: submit(
                            'unreal_capture',
                            {
                                'kind': 'material_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                            },
                        )
                    )
                field('unreal_material_inputs_file', 'Entrées matériau JSON (vide : cinq jeux prédéfinis)')
                if c.button('Préparer le matériau à paramètres scalaires et vectoriels'):
                    state['unreal_shader_type'] = 'FCysfMaterialPreviewPS'

                    def parameter_fixture():
                        suite = (
                            {
                                'material_inputs': json.loads(
                                    Path(state['unreal_material_inputs_file']).read_text(encoding='utf-8-sig')
                                )
                            }
                            if state['unreal_material_inputs_file']
                            else {}
                        )
                        submit(
                            'unreal_capture',
                            {
                                'kind': 'material_parameters_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                **suite,
                            },
                        )

                    safe(parameter_fixture)
                field('unreal_texture_inputs_file', 'Entrées texture JSON (vide : jeux prédéfinis du profil)')
                if c.button('Préparer le matériau texturé (point, répétition / clamp)'):
                    state['unreal_shader_type'] = 'FCysfMaterialTexturePS'

                    def texture_fixture():
                        suite = (
                            {
                                'material_texture_inputs': json.loads(
                                    Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig')
                                )
                            }
                            if state['unreal_texture_inputs_file']
                            else {}
                        )
                        submit(
                            'unreal_capture',
                            {
                                'kind': 'material_texture_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                **suite,
                            },
                        )

                    safe(texture_fixture)
                if c.button('Préparer le matériau bilinéaire à mips explicites'):
                    state['unreal_shader_type'] = 'FCysfMaterialMipPS'

                    def mip_fixture():
                        suite = (
                            {
                                'material_texture_inputs': json.loads(
                                    Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig')
                                )
                            }
                            if state['unreal_texture_inputs_file']
                            else {}
                        )
                        submit(
                            'unreal_capture',
                            {
                                'kind': 'material_mips_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                **suite,
                            },
                        )

                    safe(mip_fixture)
                if c.button('Préparer le matériau trilinéaire à LOD fractionnaires'):
                    state['unreal_shader_type'] = 'FCysfMaterialTrilinearPS'

                    def trilinear_fixture():
                        suite = (
                            {
                                'material_texture_inputs': json.loads(
                                    Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig')
                                )
                            }
                            if state['unreal_texture_inputs_file']
                            else {}
                        )
                        submit(
                            'unreal_capture',
                            {
                                'kind': 'material_trilinear_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                **suite,
                            },
                        )

                    safe(trilinear_fixture)
                if c.button('Préparer le matériau Texture2DArray à plusieurs couches'):
                    state['unreal_shader_type'] = 'FCysfMaterialArrayPS'

                    def array_fixture():
                        suite = (
                            {
                                'material_texture_inputs': json.loads(
                                    Path(state['unreal_texture_inputs_file']).read_text(encoding='utf-8-sig')
                                )
                            }
                            if state['unreal_texture_inputs_file']
                            else {}
                        )
                        submit(
                            'unreal_capture',
                            {
                                'kind': 'material_array_fixture',
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                                **suite,
                            },
                        )

                    safe(array_fixture)
                if c.button('Capturer les shaders du matériau'):
                    safe(
                        lambda: submit(
                            'unreal_capture',
                            {
                                'kind': 'material',
                                'material': state['unreal_material'],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'feature_level': ['sm5', 'sm6'][state['unreal_feature_level']]
                                if state['unreal_backend'] == 1
                                else 'sm6',
                                'adapter': state['unreal_adapter'],
                            },
                        )
                    )
                field('unreal_material_index', 'Index de capture du matériau')
                if c.button('Extraire le job sélectionné'):
                    safe(
                        lambda: submit(
                            'unreal_capture',
                            {
                                'kind': 'debug_dump',
                                'source': state['unreal_material_index'],
                                'shader_type': state['unreal_shader_type'],
                                'permutation': state['unreal_permutation'],
                                'vertex_factory': state['unreal_vf'],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                            },
                        )
                    )
                field('unreal_filter', 'Filtrer le catalogue')
                selected_types = [
                    row
                    for row in state['unreal_types']
                    if state['unreal_filter'].lower()
                    in (row['name'] + ' ' + row['family'] + ' ' + row['stage']).lower()
                ]
                if state['unreal_types']:
                    c.text_dim(f"{len(selected_types)} / {len(state['unreal_types'])} types enregistrés dans ce projet")
                    if i.begin_table(
                        'unreal_types', 3, i.TableFlags_.borders | i.TableFlags_.scroll_y, outer_size=c.dp2(-1, 150)
                    ):
                        for title in ('Type', 'Famille', 'Étape'):
                            i.table_setup_column(title)
                        i.table_headers_row()
                        for row in selected_types[:300]:
                            i.table_next_row()
                            for col, key in enumerate(('name', 'family', 'stage')):
                                i.table_set_column_index(col)
                                if key == 'name':
                                    clicked, _ = i.selectable(row[key], row[key] == state['unreal_shader_type'])
                                    if clicked:
                                        state['unreal_shader_type'] = row[key]
                                else:
                                    i.text_unformatted(row[key])
                        i.end_table()
                field('unreal_capture', 'Dossier capture Unreal')
                if c.button('Importer la capture'):
                    safe(lambda: submit('unreal_import', {'capture': str(Path(state['unreal_capture']).resolve())}))
                field('unreal_experiment', 'Expérience Unreal')
                if c.button('Ouvrir l’expérience Unreal'):
                    safe(lambda: state.update(unreal_report=unreal.report(state['unreal_experiment'])))
                i.end_disabled()
                c.end_section()
            r = state['unreal_report']
            if not r:
                return
            selection = r['capture']['selection']
            c.text_dim(r['capture']['engine_version'] + ' | ' + selection['shader_format'])
            c.text_dim(
                f"{selection['family']} / {selection.get('shader_type', '')} / {selection['stage']} / {selection['entry']}"
            )
            c.text_dim(
                f"Permutation {selection.get('permutation_id', 0)} | Vertex factory : {selection.get('vertex_factory', '')}"
            )
            c.text_faint(
                'Route : Unreal. La capture seule ne fournit pas les ressources et l’état nécessaires à un replay autonome.'
            )

            def compile_reason(node):
                return (
                    node['reason'].split(';')[0]
                    if node['status'] == 'compiled' and node['result'].get('host_validations')
                    else node['reason']
                )

            host_labels = {
                'passed': 'correctes',
                'rejected_outputs': 'rejetées',
                'error': 'erreur de test',
                'inconclusive': 'non concluantes',
            }
            if i.begin_table('unreal_variants', 4, i.TableFlags_.borders | i.TableFlags_.row_bg):
                for title in ('Variante', 'Compilation', 'Sorties hôte', 'Conclusion compilation'):
                    i.table_setup_column(title)
                i.table_headers_row()
                for index, node in enumerate(r['variants']):
                    i.table_next_row()
                    i.table_set_column_index(0)
                    clicked, _ = i.selectable(node['id'], index == state['unreal_variant'])
                    if clicked:
                        state['unreal_variant'] = index
                    i.table_set_column_index(1)
                    i.text_unformatted(node['status'])
                    records = node['result'].get('host_validations', [])
                    i.table_set_column_index(2)
                    c.text_dim(host_labels.get(records[-1]['state'], 'non vérifiées') if records else 'non vérifiées')
                    i.table_set_column_index(3)
                    i.text_wrapped(compile_reason(node))
                i.end_table()
            node = r['variants'][min(state['unreal_variant'], len(r['variants']) - 1)]
            suite = r['capture'].get('material_context', {}).get('input_suite')
            if suite:
                trilinear = suite['oracle'] == 'trilinear_emissive_coarse_grid4_v1'
                arrayed = suite['oracle'] == 'point_array_emissive_v1'
                textured = (
                    arrayed
                    or trilinear
                    or suite['oracle'] in ('point_texture_emissive_v1', 'bilinear_mip_emissive_grid16_v1')
                )
                mipped = trilinear or suite['oracle'] == 'bilinear_mip_emissive_grid16_v1'
                formula = (
                    'Texture2DArray * Gain, couche entière, mip 0, point'
                    if arrayed
                    else 'trilinéaire * Gain, LOD par pas de 1/16, grille du mip supérieur / 4'
                    if trilinear
                    else 'bilinéaire * Gain, LOD entier, UV grille 1/16 texel'
                    if mipped
                    else 'échantillon Texture2D * Gain, mip 0, point'
                    if textured
                    else 'max(0, Color * Gain + Bias)'
                )
                c.text_dim(f"Paramètres Material : {len(suite['cases'])} jeux x 5 tailles | {formula} | RGBA16F")
                if c.begin_section('Entrées du matériau', args.unreal_show_inputs):
                    for case in suite['cases']:
                        details = (
                            f"texture={case['texture']} | UV={case['uv_scale']} + {case['uv_offset']}"
                            if textured
                            else f"Color={case['color']} | Bias={case['bias']}"
                        )
                        i.text_wrapped(
                            f"{case['id']} : {details} | Gain={case['gain']}"
                            + (f" | LOD={case['lod']}" if mipped else '')
                            + (f" | couche={case['layer']}" if arrayed else '')
                        )
                    for dep in r['capture'].get('material_context', {}).get('dependencies', []):
                        i.text_wrapped(
                            f"{dep['key']} : {dep['width']} x {dep['height']} | {dep['mips']} mips"
                            + (f" | {dep['layers']} couches" if 'layers' in dep else '')
                            + f" | {dep['format']} | {dep['filter']} / {dep['address']} | SHA256 {dep['asset_sha256'][:16]}"
                        )
                    c.end_section()
            validations = node['result'].get('host_validations', [])
            if validations:
                latest = validations[-1]
                receipt = latest.get('receipt') or {}
                assessment = latest.get('assessment') or receipt
                c.callout(
                    'success' if latest['state'] == 'passed' else 'warning',
                    f"Sorties {host_labels[latest['state']]} | {latest['workload_id']} | {len(assessment.get('cases', []))} cas | {receipt.get('hardware', {}).get('name', '')} | aucun gain mesuré",
                )
                if receipt.get('ui_profile'):
                    clock = (
                        'temps de jeu fixé par cas, temps réel non figé'
                        if receipt['ui_profile'].get('game_time_frozen')
                        else 'temps Material non figé'
                    )
                    c.text_dim(
                        'Matériau UI / SImage Slate : RGBA16F linéaire, fond transparent, gamma désactivé ; '
                        + clock
                        + '.'
                    )
                missing = latest.get('scene_context', {}).get('unresolved_soft_packages', [])
                if missing:
                    c.text_dim(
                        f'{len(missing)} références optionnelles absentes, consignées dans le contexte ; aucun test de ces assets.'
                    )
                if c.begin_section('Résultats du workload', latest['state'] != 'passed'):
                    if latest.get('error'):
                        i.text_wrapped(latest['error'])
                    visible_cases = assessment.get('cases', [])
                    if suite:
                        ids = [''] + [case['id'] for case in suite['cases']]
                        index = ids.index(state['unreal_input_id']) if state['unreal_input_id'] in ids else 0
                        _, index = i.combo('Jeu de paramètres', index, ['Tous'] + ids[1:])
                        state['unreal_input_id'] = ids[index]
                        if state['unreal_input_id']:
                            visible_cases = [
                                case for case in visible_cases if case.get('input_id') == state['unreal_input_id']
                            ]
                        c.text_dim(
                            f"{len(visible_cases)} images affichées ; verdict calculé sur les {len(receipt.get('cases', []))} cas conservés"
                        )
                    if i.begin_table('host_cases', 5, i.TableFlags_.borders | i.TableFlags_.row_bg):
                        for title in (
                            'Cas',
                            'Groupes X / image',
                            'Sorties',
                            'Éléments différents',
                            'Premier écart (lu / attendu)',
                        ):
                            i.table_setup_column(title)
                        i.table_headers_row()
                        for case in visible_cases:
                            first = next(iter(case.get('first_mismatches', [])), None)
                            detail = (
                                f"i={first['index']} : {first['actual']} / {first['expected']}" if first else 'aucun'
                            )
                            if 'shader_exercised' in case:
                                detail = f"Shader observé : {'oui' if case['shader_exercised'] else 'non'} ; référence stable : {'oui' if case['stable'] else 'non'}"
                            if 'tint' in case:
                                detail += ' ; teinte RGBA=' + str(case['tint'])
                            if 'time_seconds' in case:
                                detail += ' ; temps=' + str(case['time_seconds']) + ' s'
                            dimensions = (
                                str(case['groups_x']) if 'groups_x' in case else f"{case['width']} x {case['height']}"
                            )
                            failures = case.get(
                                'failed_elements',
                                case.get('comparisons', {}).get('candidate', {}).get('failed_channels', 0),
                            )
                            values = (
                                case['id'],
                                dimensions,
                                'correctes' if case['passed'] else 'non validées',
                                str(failures),
                                detail,
                            )
                            i.table_next_row()
                            for col, value in enumerate(values):
                                i.table_set_column_index(col)
                                i.text_wrapped(value)
                        i.end_table()
                    for companion in receipt.get('companions', []):
                        c.text_dim(
                            'Compagnon : ' + companion['shader_type'] + ' | ' + companion['artifact_sha256'][:16]
                        )
                    if c.button('Copier les preuves du workload'):
                        i.set_clipboard_text(json.dumps(latest, indent=2, ensure_ascii=False))
                    c.end_section()
            from cyshaderforge.unreal_validation import adapter_for

            adapter = adapter_for(r['capture'])
            if adapter:
                c.text_dim('Adaptateur : ' + adapter['id'])
                replay_ready = (
                    node['result'].get('compilation', {}).get('artifact_encoding') == adapter['artifact_encoding']
                )
                if adapter['selection']['family'] == 'material' and (
                    not r['capture'].get('material_context')
                    or not r['capture'].get('uniform_buffer_layouts', {}).get('Material')
                ):
                    replay_ready = False
                    c.text_dim(
                        'Recréer une capture depuis l’index du matériau contrôlé pour conserver son asset et ses uniformes.'
                    )
                if not replay_ready:
                    c.text_dim(
                        'Recompiler la capture dans une nouvelle expérience avec le plugin actuel pour activer ce replay.'
                    )
                i.begin_disabled(active or node['status'] not in ('compiled', 'host_validated') or not replay_ready)
                if c.button('Vérifier les sorties de cette variante dans Unreal'):
                    safe(
                        lambda: submit(
                            'unreal_validate',
                            {
                                'experiment': state['unreal_experiment'],
                                'variant': node['id'],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                            },
                        )
                    )
                i.end_disabled()
            else:
                c.text_dim(
                    'Ce shader peut être testé dans une scène déclarée avec une sonde de couverture ; les scénarios contrôlés ont leur propre adaptateur.'
                )
            if c.begin_section('Validation dans une scène Unreal', bool(state['unreal_scene'])):
                field('unreal_scene', 'Fichier scene.json')
                field('unreal_scene_probe', 'ID de la variante sonde (volontairement différente)')
                c.text_dim(
                    'Chaque caméra ou cas UI doit observer la sonde. Référence répétée et restaurée ; comparaison des images, sans mesure de gain.'
                )
                i.begin_disabled(
                    active
                    or node['status'] != 'compiled'
                    or not state['unreal_scene']
                    or not state['unreal_scene_probe']
                )
                if c.button('Tester cette variante dans la scène'):
                    safe(
                        lambda: submit(
                            'unreal_scene_validate',
                            {
                                'experiment': state['unreal_experiment'],
                                'variant': node['id'],
                                'probe_variant': state['unreal_scene_probe'],
                                'scene': state['unreal_scene'],
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                                'adapter': state['unreal_adapter'],
                            },
                        )
                    )
                i.end_disabled()
                c.end_section()
            c.callout('info', 'Compilation : ' + compile_reason(node))
            compilation = node['result'].get('compilation', {})
            for diagnostic in compilation.get('diagnostics', []):
                i.text_wrapped(diagnostic)
            key = ('unreal', state['unreal_experiment'], node['id'])
            if key != diff_key:
                with History(Path(state['unreal_experiment']), writable=False) as history:
                    before = (history.source_dir(node['parent'] or r['baseline']) / 'source.hlsl').read_text(
                        encoding='utf8'
                    )
                    after = (history.source_dir(node['id']) / 'source.hlsl').read_text(encoding='utf8')
                diff.set_texts(before, after, 'cpp')
                diff_key = key
            if c.begin_section('Comparaison des sources Unreal', True):
                diff_viewer('unreal_source_diff', diff_state, diff, c.dp2(0, 200))
                c.end_section()
            i.begin_disabled(active)
            if c.button('Préparer la transformation'):
                safe(
                    lambda: submit(
                        'unreal_prepare',
                        {
                            'experiment': state['unreal_experiment'],
                            'parent': node['id'],
                            'scene': state['unreal_scene'],
                        },
                    )
                )
            i.same_line()
            if c.button('Copier le contexte Unreal'):
                i.set_clipboard_text(state['unreal_prompt'])
            c.text_dim('HLSL complet proposé')
            _, state['unreal_code'] = i.input_text_multiline('##unreal_proposal', state['unreal_code'], c.dp2(-1, 220))
            field('transformation_file', 'Recette JSON (optionnelle)')
            if c.primary_button('Compiler la proposition dans Unreal'):
                safe(
                    lambda: submit(
                        'unreal_propose',
                        {
                            'experiment': state['unreal_experiment'],
                            'parent': node['id'],
                            'code': state['unreal_code'],
                            'engine_root': state['unreal_engine'],
                            'host_project': state['unreal_host'],
                        },
                    )
                )
            field('unreal_export', 'Dossier export Unreal')
            if c.button('Exporter l’expérience Unreal'):
                safe(
                    lambda: submit(
                        'unreal_export',
                        {'experiment': state['unreal_experiment'], 'destination': state['unreal_export']},
                    )
                )
            i.end_disabled()

        def draw_unreal_jobs(active):
            c.callout(
                'info',
                'Jobs réellement observés : type, étape, vertex factory et permutation. Le lot compile chaque contexte séparément et conserve les essais pour reprendre après interruption. La compilation ne valide pas les sorties.',
            )
            field('unreal_engine', 'Installation Unreal')
            field('unreal_host', 'Projet hôte .uproject')
            field('unreal_material_index', 'Index de captures natives ou de dumps')
            field('unreal_jobs_query', 'Filtrer les jobs observés')
            i.begin_disabled(active)
            if c.button('Indexer les jobs observés'):
                safe(
                    lambda: submit(
                        'unreal_jobs',
                        {'source': state['unreal_material_index'], 'query': state['unreal_jobs_query'], 'limit': 100},
                    )
                )
            result = state['unreal_jobs_result']
            if result:
                if c.begin_section('Couverture des captures filtrées', False):
                    for cell in result.get('coverage', {}).get('cells', []):
                        c.text_dim(
                            f"{cell['shader_format']} / {cell['family']} / {cell['stage']} : {cell['jobs']} captures"
                        )
                    c.end_section()
                if result['errors'] and c.begin_section('Diagnostics des captures', False):
                    for error in result['errors']:
                        i.text_wrapped(json.dumps(error, ensure_ascii=False))
                    c.end_section()
                c.text_dim(
                    f"{len(result['jobs'])} affichés / {result['total']} correspondances | {len(result['errors'])} entrées non lisibles | {len(state['unreal_job_ids'])} sélectionnés (maximum 64)"
                )
                if i.begin_table(
                    'observed_jobs',
                    6,
                    i.TableFlags_.borders | i.TableFlags_.row_bg | i.TableFlags_.scroll_y,
                    outer_size=c.dp2(-1, 190),
                ):
                    for title in ('Choix / Type', 'Famille', 'Étape', 'Format cible', 'Vertex factory', 'Permutation'):
                        i.table_setup_column(title)
                    i.table_headers_row()
                    for row in result['jobs']:
                        selected = row['id'] in state['unreal_job_ids']
                        s = row['selection']
                        i.table_next_row()
                        i.table_set_column_index(0)
                        changed, checked = i.checkbox(s['shader_type'] + '##' + row['id'], selected)
                        if changed:
                            if checked and len(state['unreal_job_ids']) < 64:
                                state['unreal_job_ids'].add(row['id'])
                            elif not checked:
                                state['unreal_job_ids'].discard(row['id'])
                        for col, value in enumerate(
                            (s['family'], s['stage'], s['shader_format'], s['vertex_factory'], str(s['permutation'])), 1
                        ):
                            i.table_set_column_index(col)
                            c.text_dim(value)
                    i.end_table()
                if result['next_offset'] is not None and c.button('Page suivante'):
                    safe(
                        lambda: submit(
                            'unreal_jobs',
                            {
                                'source': state['unreal_material_index'],
                                'query': state['unreal_jobs_query'],
                                'limit': 100,
                                'offset': result['next_offset'],
                            },
                        )
                    )
            if state['unreal_job_ids'] and c.button('Créer un lot avec les jobs sélectionnés'):
                safe(
                    lambda: submit(
                        'unreal_batch_create',
                        {'source': state['unreal_material_index'], 'job_ids': sorted(state['unreal_job_ids'])},
                    )
                )
            field('unreal_batch', 'Dossier du lot Unreal')
            if c.button('Ouvrir / actualiser le lot'):
                safe(lambda: submit('unreal_batch_inspect', {'batch': state['unreal_batch']}))
            _, state['unreal_batch_max'] = i.input_int('Jobs à traiter', state['unreal_batch_max'])
            state['unreal_batch_max'] = max(1, min(64, state['unreal_batch_max']))
            _, state['unreal_batch_retry'] = i.checkbox('Réessayer les erreurs techniques', state['unreal_batch_retry'])
            if c.primary_button('Compiler / reprendre le lot'):
                safe(
                    lambda: submit(
                        'unreal_batch_run',
                        {
                            'batch': state['unreal_batch'],
                            'engine_root': state['unreal_engine'],
                            'host_project': state['unreal_host'],
                            'max_jobs': state['unreal_batch_max'],
                            'retry_errors': state['unreal_batch_retry'],
                        },
                    )
                )
            i.end_disabled()
            batch = state['unreal_batch_result']
            if batch:
                c.text_dim('État : ' + json.dumps(batch['counts'], ensure_ascii=False))
                if c.begin_section('Couverture des compilations du lot', False):
                    for cell in batch.get('coverage', {}).get('cells', []):
                        c.text_dim(
                            f"{cell['shader_format']} / {cell['family']} / {cell['stage']} : "
                            + json.dumps(cell['states'], ensure_ascii=False)
                        )
                    c.end_section()
                if i.begin_table(
                    'unreal_batch_jobs',
                    6,
                    i.TableFlags_.borders | i.TableFlags_.row_bg | i.TableFlags_.scroll_y,
                    outer_size=c.dp2(-1, 220),
                ):
                    for title in (
                        'Type (ouvrir son expérience)',
                        'Étape',
                        'Format cible',
                        'VF / permutation',
                        'Résultat',
                        'Tentatives',
                    ):
                        i.table_setup_column(title)
                    i.table_headers_row()
                    for job in batch['batch']['jobs']:
                        i.table_next_row()
                        i.table_set_column_index(0)
                        clicked, _ = i.selectable(job['selection']['shader_type'] + '##batch-' + job['id'], False)
                        if clicked and job['attempts'] and job['attempts'][-1].get('experiment'):

                            def open_job(job=job):
                                from cyshaderforge import unreal

                                path = str(Path(state['unreal_batch']) / job['attempts'][-1]['experiment'])
                                state.update(
                                    unreal_experiment=path, unreal_report=unreal.report(path), unreal_variant=0
                                )

                            safe(open_job)
                        vf = job['selection']['vertex_factory'] or 'aucune'
                        for col, value in enumerate(
                            (
                                job['selection']['stage'],
                                job['selection']['shader_format'],
                                f"{vf} / {job['selection']['permutation']}",
                                job['state'],
                                str(len(job['attempts'])),
                            ),
                            1,
                        ):
                            i.table_set_column_index(col)
                            c.text_dim(value)
                    i.end_table()
            field('unreal_batch_export', 'Dossier export du lot')
            i.begin_disabled(active)
            if c.button('Exporter le lot et ses preuves'):
                safe(
                    lambda: submit(
                        'unreal_batch_export',
                        {'batch': state['unreal_batch'], 'destination': state['unreal_batch_export']},
                    )
                )
            i.end_disabled()

        def draw_unreal_scene_suite(active):
            c.callout(
                'info',
                'Lots de variantes/scènes explicites. Référence répétée et restaurée, sonde obligatoire, aucun gain de performance revendiqué.',
            )
            field('unreal_engine', 'Moteur Unreal')
            field('unreal_host', 'Projet hôte Unreal')
            _, state['unreal_backend'] = i.combo(
                'Backend du nouveau lot', state['unreal_backend'], ['DirectX 12', 'Vulkan']
            )
            _, state['unreal_adapter'] = i.input_int('GPU du nouveau lot', state['unreal_adapter'])
            state['unreal_adapter'] = max(0, state['unreal_adapter'])
            field('unreal_suite_plan', 'Fichier JSON des variantes et scènes')
            field('unreal_suite_destination', 'Nouveau dossier du lot')
            i.begin_disabled(active)
            if c.button('Créer le lot de validations de scènes'):

                def create_suite():
                    from cyshaderforge.unreal_scene_suite import items_from_file

                    submit(
                        'unreal_scene_suite_create',
                        {
                            'items': items_from_file(state['unreal_suite_plan']),
                            'destination': state['unreal_suite_destination'],
                            'backend': ['d3d12', 'vulkan'][state['unreal_backend']],
                            'adapter': state['unreal_adapter'],
                        },
                    )

                safe(create_suite)
            field('unreal_suite', 'Dossier du lot de scènes')
            if c.button('Ouvrir / vérifier le lot de scènes'):
                safe(lambda: submit('unreal_scene_suite_inspect', {'suite': state['unreal_suite']}))
            _, state['unreal_suite_max'] = i.input_int('Validations à traiter', state['unreal_suite_max'])
            state['unreal_suite_max'] = max(1, min(16, state['unreal_suite_max']))
            _, state['unreal_suite_retry'] = i.checkbox(
                'Réessayer les erreurs du lot de scènes', state['unreal_suite_retry']
            )
            if c.primary_button('Valider / reprendre les scènes'):
                safe(
                    lambda: submit(
                        'unreal_scene_suite_run',
                        {
                            'suite': state['unreal_suite'],
                            'engine_root': state['unreal_engine'],
                            'host_project': state['unreal_host'],
                            'max_items': state['unreal_suite_max'],
                            'retry_errors': state['unreal_suite_retry'],
                        },
                    )
                )
            i.end_disabled()
            result = state['unreal_suite_result']
            if result:
                c.text_dim('État : ' + json.dumps(result['counts'], ensure_ascii=False))
                c.text_dim(
                    f"Lot enregistré : {result['plan']['backend']} / adaptateur demandé {result['plan']['adapter']}"
                )
                c.text_dim(
                    f"{len(result['configurations'])} configuration(s) matérielle(s) observée(s) ; jamais fusionnées en un gain."
                )
                for configuration in result['configurations']:
                    hardware = configuration['hardware']
                    c.text_dim(
                        f"{hardware['name']} / pilote {hardware['driver_version']} / {configuration['backend']} / UE {configuration['engine_version']}"
                    )
                if i.begin_table(
                    'scene_suite_rows',
                    5,
                    i.TableFlags_.borders | i.TableFlags_.row_bg | i.TableFlags_.scroll_y,
                    outer_size=c.dp2(-1, 220),
                ):
                    for title in (
                        'Variante / scène',
                        'Shader / permutation',
                        'Étape / format',
                        'Résultat',
                        'Tentatives',
                    ):
                        i.table_setup_column(title)
                    i.table_headers_row()
                    for row, item in zip(result['plan']['items'], result['suite']['items']):
                        i.table_next_row()
                        i.table_set_column_index(0)
                        clicked, _ = i.selectable(row['id'] + '##suite-row', False)
                        if clicked:

                            def open_suite_row(row=row):
                                from cyshaderforge import unreal

                                experiment = str(Path(state['unreal_suite']) / row['experiment'])
                                report = unreal.report(experiment)
                                index = next(j for j, v in enumerate(report['variants']) if v['id'] == row['variant'])
                                state.update(
                                    unreal_experiment=experiment,
                                    unreal_report=report,
                                    unreal_variant=index,
                                    unreal_scene=str(Path(state['unreal_suite']) / row['scene']),
                                    unreal_scene_probe=row['probe_variant'],
                                )

                            safe(open_suite_row)
                        for col, value in enumerate(
                            (
                                row['selection']['shader_type']
                                + ' / '
                                + str(row['selection'].get('permutation_id', 0)),
                                row['selection']['stage'] + ' / ' + row['selection']['shader_format'],
                                item['state'],
                                str(len(item['attempts'])),
                            ),
                            1,
                        ):
                            i.table_set_column_index(col)
                            i.text_wrapped(value)
                    i.end_table()
            field('unreal_suite_export', 'Nouveau dossier export des scènes')
            i.begin_disabled(active)
            if c.button('Exporter le lot de scènes et ses preuves'):
                safe(
                    lambda: submit(
                        'unreal_scene_suite_export',
                        {'suite': state['unreal_suite'], 'destination': state['unreal_suite_export']},
                    )
                )
            i.end_disabled()

        def draw_quest_campaign(active):
            c.callout(
                'info',
                'Prepared campaigns: Materials use four trials; declared buffer/texture compute uses original / candidate / restored in one APK; legacy compute uses two APKs. No performance gain claimed.',
            )
            if args.quest_show_campaign_prepare:
                i.set_next_item_open(True, i.Cond_.once)
            if i.collapsing_header('Prepare campaign rows'):
                field('quest_campaign_plan', 'Rows JSON file')
                if c.button('Load campaign rows'):

                    def load_rows():
                        from cyshaderforge.unreal_android_campaign import items_from_file

                        state['quest_campaign_rows'] = json.dumps(
                            items_from_file(state['quest_campaign_plan']), indent=2, ensure_ascii=False
                        )

                    safe(load_rows)
                field('unreal_experiment', 'Compiled Unreal experiment')
                if c.button('Open compiled campaign experiment'):

                    def open_campaign_experiment():
                        from cyshaderforge import unreal

                        report = unreal.report(state['unreal_experiment'])
                        state['unreal_report'] = report
                        state['unreal_variant'] = min(state['unreal_variant'], len(report['variants']) - 1)

                    safe(open_campaign_experiment)
                report = state['unreal_report']
                if report:
                    choices = [v['id'] + ' | ' + v['status'] for v in report['variants']]
                    _, state['unreal_variant'] = i.combo(
                        'Campaign candidate', min(state['unreal_variant'], len(choices) - 1), choices
                    )
                if c.button('Add current Quest Material selection'):

                    def add_row():
                        report = state['unreal_report']
                        if not report or not state['quest_probe'] or not state['quest_apk']:
                            raise ValueError('Select a compiled candidate, coverage probe and APK in Quest / XR first')
                        rows = json.loads(state['quest_campaign_rows'])
                        row = {
                            'id': 'shader-' + str(len(rows) + 1),
                            'kind': 'material_scene',
                            'experiment': str(Path(state['unreal_experiment']).resolve()),
                            'variant': report['variants'][state['unreal_variant']]['id'],
                            'probe_variant': state['quest_probe'],
                            'apk': str(Path(state['quest_apk']).resolve()),
                            'map': state['quest_map'],
                            'material': state['quest_material'],
                            'xr': state['quest_xr'],
                        }
                        if state['quest_scene_plan']:
                            from cyshaderforge.unreal_android_scene_plan import load

                            row['scene_plan'] = load(state['quest_scene_plan'])
                        rows.append(row)
                        state['quest_campaign_rows'] = json.dumps(rows, indent=2, ensure_ascii=False)

                    safe(add_row)
                field('quest_baseline_apk', 'Global compute original APK')
                field('quest_candidate_apk', 'Global compute candidate APK')
                if c.button('Add current Global compute selection'):

                    def add_compute_row():
                        report = state['unreal_report']
                        if not report or not state['quest_baseline_apk'] or not state['quest_candidate_apk']:
                            raise ValueError('Open a compiled Global compute experiment and choose both APKs first')
                        if report['capture']['selection'].get('shader_type') != 'FCysfRuntimeProbeCS':
                            raise ValueError('Choose the controlled FCysfRuntimeProbeCS compute experiment')
                        rows = json.loads(state['quest_campaign_rows'])
                        rows.append(
                            {
                                'id': 'compute-' + str(len(rows) + 1),
                                'kind': 'global_compute',
                                'experiment': str(Path(state['unreal_experiment']).resolve()),
                                'variant': report['variants'][state['unreal_variant']]['id'],
                                'baseline_apk': str(Path(state['quest_baseline_apk']).resolve()),
                                'candidate_apk': str(Path(state['quest_candidate_apk']).resolve()),
                            }
                        )
                        state['quest_campaign_rows'] = json.dumps(rows, indent=2, ensure_ascii=False)

                    safe(add_compute_row)
                field('quest_apk', 'Declared compute APK')
                field('quest_compute_plan', 'Buffer / texture compute inputs JSON')
                if c.button('Add current declared compute selection'):

                    def add_buffer_row():
                        from cyshaderforge.unreal_compute_plan import load_any as load

                        report = state['unreal_report']
                        shader = report['capture']['selection'].get('shader_type') if report else None
                        kind = {'FCysfBufferProbeCS': 'buffer_compute', 'FCysfTextureProbeCS': 'texture_compute'}.get(
                            shader
                        )
                        if not kind:
                            raise ValueError('Open a compiled declared buffer or texture compute experiment first')
                        rows = json.loads(state['quest_campaign_rows'])
                        rows.append(
                            {
                                'id': 'compute-' + str(len(rows) + 1),
                                'kind': kind,
                                'experiment': str(Path(state['unreal_experiment']).resolve()),
                                'variant': report['variants'][state['unreal_variant']]['id'],
                                'apk': str(Path(state['quest_apk']).resolve()),
                                'compute_plan': load(state['quest_compute_plan']),
                            }
                        )
                        state['quest_campaign_rows'] = json.dumps(rows, indent=2, ensure_ascii=False)

                    safe(add_buffer_row)
                c.text_dim(
                    'Rows: Material + probe, legacy compute + two APKs, or declared compute + one APK + buffer/texture inputs'
                )
                _, state['quest_campaign_rows'] = i.input_text_multiline(
                    '##quest-campaign-rows', state['quest_campaign_rows'], c.dp2(-1, 210)
                )
                field('quest_campaign_destination', 'New campaign directory')
                i.begin_disabled(active)
                if c.button('Prepare campaign snapshots'):
                    safe(
                        lambda: submit(
                            'unreal_android_campaign_create',
                            {
                                'items': json.loads(state['quest_campaign_rows']),
                                'destination': state['quest_campaign_destination'],
                            },
                        )
                    )
                i.end_disabled()
            field('quest_campaign', 'Saved campaign directory')
            field('android_device', 'ADB device (optional)')
            _, state['quest_campaign_max'] = i.input_int('Maximum rows this run', state['quest_campaign_max'])
            state['quest_campaign_max'] = max(1, min(16, state['quest_campaign_max']))
            _, state['quest_campaign_retry'] = i.checkbox('Retry error rows', state['quest_campaign_retry'])
            i.begin_disabled(active)
            if c.button('Open / independently verify campaign'):
                safe(lambda: submit('unreal_android_campaign_inspect', {'campaign': state['quest_campaign']}))
            i.same_line()
            if c.button('Preview next run'):
                safe(
                    lambda: submit(
                        'unreal_android_campaign_preview',
                        {
                            'campaign': state['quest_campaign'],
                            'max_items': state['quest_campaign_max'],
                            'retry_errors': state['quest_campaign_retry'],
                        },
                    )
                )
            i.same_line()
            if c.primary_button('Run / resume pending Quest rows'):

                def launch_campaign():
                    state['quest_campaign_preview'] = None
                    submit(
                        'unreal_android_campaign_run',
                        {
                            'campaign': state['quest_campaign'],
                            'android_device': state['android_device'],
                            'worker_timeout': 180,
                            'max_items': state['quest_campaign_max'],
                            'retry_errors': state['quest_campaign_retry'],
                        },
                    )

                safe(launch_campaign)
            i.end_disabled()
            preview = state['quest_campaign_preview']
            if preview and (
                Path(preview['directory']).resolve() != Path(state['quest_campaign']).resolve()
                or preview['max_items'] != state['quest_campaign_max']
                or preview['retry_errors'] != state['quest_campaign_retry']
            ):
                preview = None
            if preview:
                c.text_dim(
                    f"Saved run preview: {preview['selected_count']} rows / {preview['processes']} application launches / {preview['planned_readbacks']} readbacks / {len(preview['apks'])} APKs"
                )
                c.text_dim(
                    'Inputs verified. Device readiness is not checked; counts describe the saved plan, with no duration or gain estimate.'
                )
                if i.collapsing_header('Planned row sequence'):
                    for row in preview['items']:
                        c.text_dim(
                            row['id']
                            + ' | '
                            + row['action']
                            + ' | '
                            + str(row['cases'])
                            + ' cases | '
                            + ' > '.join(t['role'] for t in row['trials'])
                        )
            result = state['quest_campaign_result']
            if result:
                c.text_dim('Rows: ' + json.dumps(result['counts']) + ' | Finished: ' + str(result['finished']))
                c.text_dim(
                    'Retained evidence is an earlier trial, not a new headset run. Terminal rows are preserved on resume.'
                )
                c.text_dim('Select a row, then open Quest / XR to examine its sources and assessment.')
                if i.begin_table(
                    'quest-campaign-rows',
                    5,
                    i.TableFlags_.borders | i.TableFlags_.row_bg | i.TableFlags_.scroll_y,
                    outer_size=c.dp2(-1, 240),
                ):
                    for title in ('Row / stage', 'Shader', 'Cases', 'State / origin', 'Attempts'):
                        i.table_setup_column(title)
                    i.table_headers_row()
                    for row, item in zip(result['plan']['items'], result['campaign']['items']):
                        i.table_next_row()
                        i.table_set_column_index(0)
                        clicked, _ = i.selectable(row['id'] + ' / ' + row['selection']['stage'], False)
                        if clicked:

                            def open_row(row=row, item=item):
                                from cyshaderforge import unreal

                                root = Path(result['directory']) / row['experiment']
                                report = unreal.report(root)
                                index = next(n for n, v in enumerate(report['variants']) if v['id'] == row['variant'])
                                from cyshaderforge.unreal_android_campaign_workloads import workload, kind

                                adapter = workload(row)
                                state.update(
                                    unreal_experiment=str(root),
                                    unreal_report=report,
                                    unreal_variant=index,
                                    quest_result=None,
                                    quest_proof='',
                                )
                                if kind(row) == 'global_compute':
                                    state.update(
                                        quest_baseline_apk=str(Path(result['directory']) / row['baseline_apk']),
                                        quest_candidate_apk=str(Path(result['directory']) / row['candidate_apk']),
                                        quest_apk=str(Path(result['directory']) / row['candidate_apk']),
                                        quest_mode=0,
                                        quest_xr=False,
                                        quest_scene_plan='',
                                        quest_compute_plan='',
                                        quest_probe='',
                                        quest_expected_hash=row['request']['candidate']['output_hash'],
                                    )
                                elif kind(row) in ('buffer_compute', 'texture_compute'):
                                    state.update(
                                        quest_apk=str(Path(result['directory']) / row['apk']),
                                        quest_mode=3 if kind(row) == 'texture_compute' else 2,
                                        quest_xr=False,
                                        quest_scene_plan='',
                                        quest_probe='',
                                        quest_baseline_apk='',
                                        quest_candidate_apk='',
                                        quest_compute_plan=str(root.parent / 'compute-plan.json'),
                                        quest_expected_hash=row['request']['candidate']['output_hash'],
                                    )
                                else:
                                    state.update(
                                        quest_probe=row['probe_variant'],
                                        quest_apk=str(Path(result['directory']) / row['apk']),
                                        quest_map=row['map'],
                                        quest_material=row['material'],
                                        quest_xr=row['request']['xr'],
                                        quest_mode=1,
                                        quest_scene_plan=str(root.parent / 'scene-plan.json')
                                        if row['request'].get('scene_plan')
                                        else '',
                                    )
                                if item['state'] in ('passed', 'rejected_outputs', 'inconclusive'):
                                    record = next(
                                        r
                                        for r in report['variants'][index]['result'][adapter.validation_key]
                                        if r['id'] == item['attempts'][-1]['validation_id']
                                    )
                                    if kind(row) == 'global_compute':
                                        state['quest_result'] = record['receipt']
                                        state['quest_proof'] = str(root / record['directory'] / 'android-proof.json')
                                    else:
                                        value = record['assessment']
                                        state['quest_result'] = {**value, **value['hardware']}
                                        state['quest_proof'] = str(root / record['directory'] / 'assessment.json')

                            safe(open_row)
                        origin = item['attempts'][-1].get('origin', '') if item['attempts'] else ''
                        from cyshaderforge.unreal_android_campaign_workloads import workload

                        cells = (
                            row['selection'].get('shader_type', 'unknown'),
                            str(workload(row).case_count(row['request'])),
                            item['state'] + ' / ' + origin,
                            str(len(item['attempts'])),
                        )
                        for col, value in enumerate(cells, 1):
                            i.table_set_column_index(col)
                            i.text_unformatted(value)
                    i.end_table()
                for item in result['campaign']['items']:
                    if item['state'] == 'error':
                        c.callout('warning', item['id'] + ': ' + item['attempts'][-1].get('error', 'Unknown error'))
                for configuration in result['configurations']:
                    hardware = configuration['hardware']
                    c.text_dim(
                        hardware['gpu']
                        + ' | '
                        + hardware['driver_version']
                        + ' | '
                        + configuration.get('map', configuration.get('oracle', 'unknown'))
                    )
                i.text_wrapped(result['scope'])
            field('quest_campaign_export', 'New campaign export directory')
            i.begin_disabled(active)
            if c.button('Export campaign, APKs and evidence'):
                safe(
                    lambda: submit(
                        'unreal_android_campaign_export',
                        {'campaign': state['quest_campaign'], 'destination': state['quest_campaign_export']},
                    )
                )
            i.end_disabled()

        def draw_options():
            if installer.managed:
                c.section_title(c.tr('Updates'))
                if args.cy_updated_from:
                    c.text_dim(c.tr('Previous version') + ' ' + args.cy_updated_from)
                if installer.status:
                    c.callout('info', c.tr(installer.status))
                i.begin_disabled(not installer.available or installer.busy)
                if c.button(label('Check for updates')):
                    safe(installer.open_window)
                i.end_disabled()
            if c.begin_properties("options"):
                c.property(c.tr("Language"))
                changed, index = i.combo("##lang", 0 if state["lang"] == "en" else 1, ["English", "Français"])
                if changed:
                    preferences({'language': ('en', 'fr')[index]})
                themes = THEMES
                c.property(c.tr("Theme"))
                changed, index = i.combo("##theme", themes.index(state["theme"]), list(themes))
                if changed:
                    preferences({'theme': themes[index]})
                c.property(c.tr("Text size"))
                changed, font = i.slider_float("##font", state["font"], 13.0, 24.0)
                if changed:
                    preferences({'font': font})
                c.end_properties()
            if c.button(label("Save preferences")):
                safe(lambda: preferences({'save': True}))
            field("config_file", "Configuration file")
            if c.button(label("Save configuration")):
                safe(save_config)
            i.same_line()
            if c.button(label("Load configuration")):

                safe(load_config)
            _, state["autosave"] = i.checkbox(label("Autosave configuration"), state["autosave"])
            c.section_title(c.tr("Licenses"))
            for text in (
                "CyShaderForge: GPL-3.0-only — LICENCES/",
                "CyMCPSDK: MIT — github.com/MrMybal/CyMCPSDK",
                f"CyUI {cyui_version}: MIT — github.com/MrMybal/CyUI",
                "Dear ImGui / imgui-bundle: MIT",
                "DXC: Microsoft / LLVM; Vulkan-Headers / SPIRV-Reflect: LICENCES/",
            ):
                i.text_unformatted(text)

        def draw_quest(active):
            def camera_parameters():
                if not state['quest_scene_plan']:
                    return {}
                from cyshaderforge.unreal_android_scene_plan import load

                return {'scene_plan': load(state['quest_scene_plan'])}

            c.callout(
                'info',
                'Cooked Unreal Android qualification on the connected Quest. Use the private CyShaderForge harness APK. Scene images and GPU capture intervals do not establish a whole-game speedup.',
            )
            if i.collapsing_header('Build / cook a qualification APK'):
                c.text_dim('Post-process qualification uses a private Android host prepared with --mobile-hdr.')
                field('unreal_engine', 'Unreal engine directory')
                field('unreal_host', 'Private Unreal host project')
                field('quest_package_destination', 'New package directory')
                i.begin_disabled(active)
                if c.button('Build Android APK'):
                    safe(
                        lambda: submit(
                            'unreal_android_package',
                            {
                                'engine_root': state['unreal_engine'],
                                'host_project': state['unreal_host'],
                                'destination': state['quest_package_destination'],
                                'maps': ['/Game/CysfScene/Scene'],
                                'worker_timeout': 1800,
                            },
                        )
                    )
                i.end_disabled()
            field('quest_apk', 'Qualification APK')
            field('android_device', 'ADB device (optional)')
            changed, state['quest_mode'] = i.combo(
                'Workload##quest',
                state['quest_mode'],
                [
                    'Legacy Global / CPU oracle',
                    'Cooked scene / camera plan',
                    'Declared input buffer / CPU oracle',
                    'Declared texture mips / CPU oracle',
                ],
            )
            defaults = {
                str(ROOT / 'examples/unreal' / name)
                for name in ('buffer-compute-plan.v1.json', 'texture-compute-plan.v1.json')
            }
            if changed and state['quest_mode'] in (2, 3) and state['quest_compute_plan'] in defaults:
                state['quest_compute_plan'] = str(
                    ROOT
                    / 'examples/unreal'
                    / ('texture-compute-plan.v1.json' if state['quest_mode'] == 3 else 'buffer-compute-plan.v1.json')
                )
            if state['quest_mode'] == 1:
                field('quest_map', 'Cooked scene map')
                field('quest_scene_plan', 'Camera plan JSON (optional)')
                _, state['quest_xr'] = i.checkbox('Require an active OpenXR session', state['quest_xr'])
            if state['quest_mode'] in (2, 3):
                field('quest_compute_plan', 'Declared compute plan JSON')
            if state['quest_mode'] != 1:
                field('quest_expected_hash', 'Expected Global Shader output hash (optional)')
            field('quest_destination', 'New proof directory')
            i.begin_disabled(active)
            if c.primary_button('Run on Quest'):

                def run_quest():
                    mode = ['compute', 'scene', 'buffer', 'texture'][state['quest_mode']]
                    options = camera_parameters() if mode == 'scene' else {}
                    if mode in ('buffer', 'texture'):
                        from cyshaderforge.unreal_compute_plan import load_any as load

                        options['compute_plan'] = load(state['quest_compute_plan'])
                    submit(
                        'unreal_android_run',
                        {
                            'apk': state['quest_apk'],
                            'android_device': state['android_device'],
                            'mode': mode,
                            'xr': state['quest_xr'] if mode == 'scene' else False,
                            'map': state['quest_map'],
                            'expected_output_hash': state['quest_expected_hash'],
                            'destination': state['quest_destination'],
                            'worker_timeout': 300,
                            **options,
                        },
                    )

                safe(run_quest)
            i.end_disabled()
            if i.collapsing_header('Validate a compiled Android variant'):
                field('unreal_experiment', 'Unreal experiment directory')
                field('quest_baseline_apk', 'Original cooked APK')
                field('quest_candidate_apk', 'Candidate cooked APK')
                i.begin_disabled(active)
                if c.button('Validate selected variant on Quest'):

                    def validate_quest():
                        from cyshaderforge import unreal

                        report = unreal.report(state['unreal_experiment'])
                        variant = report['variants'][min(state['unreal_variant'], len(report['variants']) - 1)]['id']
                        submit(
                            'unreal_android_validate',
                            {
                                'experiment': state['unreal_experiment'],
                                'variant': variant,
                                'baseline_apk': state['quest_baseline_apk'],
                                'candidate_apk': state['quest_candidate_apk'],
                                'android_device': state['android_device'],
                                'worker_timeout': 300,
                            },
                        )

                    safe(validate_quest)
                i.end_disabled()
            if args.quest_show_buffer:
                i.set_next_item_open(True, i.Cond_.once)
            if i.collapsing_header('Validate declared compute resources'):
                field('unreal_experiment', 'Buffer / texture compute experiment')
                if c.button('Open declared compute experiment'):
                    from cyshaderforge import unreal

                    def open_buffer():
                        value = unreal.report(state['unreal_experiment'])
                        state['unreal_report'] = value
                        state['unreal_variant'] = min(state['unreal_variant'], len(value['variants']) - 1)
                        adopt_material_context(value)

                    safe(open_buffer)
                report = state['unreal_report']
                if report:
                    choices = [v['id'] + ' | ' + v['status'] for v in report['variants']]
                    _, state['unreal_variant'] = i.combo(
                        'Candidate##quest-buffer', min(state['unreal_variant'], len(choices) - 1), choices
                    )
                field('quest_compute_plan', 'Declared buffer / texture inputs and scalar cases')
                c.text_dim(
                    'Uses one APK and three trials: original, compiled candidate, restored original. Exact outputs and 64 guards; no timing claim.'
                )
                i.begin_disabled(active or not report)
                if c.primary_button('Validate compute resources on Quest'):

                    def validate_buffers():
                        from cyshaderforge.unreal_compute_plan import load_any as load

                        operation = {
                            'FCysfBufferProbeCS': 'unreal_android_buffer_validate',
                            'FCysfTextureProbeCS': 'unreal_android_texture_validate',
                        }.get(report['capture']['selection'].get('shader_type'))
                        if not operation:
                            raise ValueError('Choose the declared buffer or texture compute experiment')
                        submit(
                            operation,
                            {
                                'experiment': state['unreal_experiment'],
                                'variant': report['variants'][state['unreal_variant']]['id'],
                                'apk': state['quest_apk'],
                                'compute_plan': load(state['quest_compute_plan']),
                                'android_device': state['android_device'],
                                'worker_timeout': 180,
                            },
                        )

                    safe(validate_buffers)
                i.end_disabled()
            if args.quest_show_material:
                i.set_next_item_open(True, i.Cond_.once)
            if i.collapsing_header('Validate a cooked Material shader'):
                field('unreal_experiment', 'Unreal experiment directory')
                if c.button('Open Material experiment'):
                    from cyshaderforge import unreal

                    def open_material():
                        value = unreal.report(state['unreal_experiment'])
                        state['unreal_report'] = value
                        adopt_material_context(value)

                    safe(open_material)
                report = state['unreal_report']
                if report:
                    variants = report['variants']
                    choices = [
                        v['id']
                        + ' | '
                        + v['status']
                        + ' | '
                        + str(v.get('metadata', {}).get('changes', 'Original'))[:70]
                        for v in variants
                    ]
                    _, state['unreal_variant'] = i.combo(
                        'Candidate##quest-material', min(state['unreal_variant'], len(variants) - 1), choices
                    )
                    probe_index = next((n + 1 for n, v in enumerate(variants) if v['id'] == state['quest_probe']), 0)
                    _, probe_index = i.combo(
                        'Coverage probe##quest-material', probe_index, ['Select a visibly different probe'] + choices
                    )
                    state['quest_probe'] = variants[probe_index - 1]['id'] if probe_index else ''
                field('quest_material', 'Exact Material object path')
                c.text_dim('Uses the APK and scene map above. The probe must visibly change every camera view.')
                i.begin_disabled(active or not report or not state['quest_probe'])
                if c.primary_button('Validate Material on Quest'):
                    safe(
                        lambda: submit(
                            'unreal_android_scene_validate',
                            {
                                'experiment': state['unreal_experiment'],
                                'variant': report['variants'][state['unreal_variant']]['id'],
                                'probe_variant': state['quest_probe'],
                                'apk': state['quest_apk'],
                                'map': state['quest_map'],
                                'material': state['quest_material'],
                                'android_device': state['android_device'],
                                'xr': state['quest_xr'],
                                'worker_timeout': 180,
                                **camera_parameters(),
                            },
                        )
                    )
                i.end_disabled()
            field('quest_proof', 'Saved Android proof / shader assessment')
            if c.button('Open saved proof'):
                safe(open_quest_proof)
            result = state['quest_result']
            if result:
                c.callout(
                    'success' if result['passed'] else 'warning',
                    result.get('state', 'Passed' if result['passed'] else 'Rejected / inconclusive'),
                )
                i.text_wrapped(
                    str(result.get('scope', 'Independent integer CPU oracle and buffer guards; no performance claim'))
                )
                i.text_unformatted(
                    'GPU: ' + result.get('gpu', 'unknown') + ' | Driver: ' + result.get('driver_version', 'unknown')
                )
                i.text_unformatted('XR active: ' + str(result.get('xr_active', 'not requested')))
                rendering = result.get('rendering_configuration')
                if rendering:
                    i.text_unformatted(
                        'Mobile HDR: '
                        + str(rendering['mobile_hdr'])
                        + ' | Post-processing: '
                        + str(rendering['post_processing'])
                        + ' | Tonemapper: '
                        + str(rendering['tone_mapper'])
                    )
                    if 'backbuffer_dither_bits' in rendering:
                        bits = rendering['backbuffer_dither_bits']
                        i.text_unformatted(
                            'Quantization dither override: '
                            + (str(bits) + ' bits (amplitude only)' if bits else 'engine default')
                        )
                    policy = rendering.get('capture_policy')
                    if policy:
                        i.text_unformatted(
                            'Plan warmup: '
                            + str(policy['plan_warmup_captures'])
                            + ' unmeasured captures | Per case: '
                            + str(policy['per_case_warmup'])
                            + ' warmup + '
                            + str(policy['per_case_repetitions'])
                            + ' GPU samples'
                        )
                if result.get('workload_id') == 'unreal_android_material_scene_v1':
                    i.text_unformatted(
                        'Reference stable: '
                        + str(result['stable'])
                        + ' | Visible shader contribution: '
                        + str(result['shader_exercised'])
                    )
                    if i.begin_table('quest-material-cases', 4, i.TableFlags_.borders | i.TableFlags_.row_bg):
                        for title in ('View', 'Correctness', 'Probe changed pixels', 'Failed candidate channels'):
                            i.table_setup_column(title)
                        i.table_headers_row()
                        for row in result['cases']:
                            i.table_next_row()
                            verdict = (
                                'Inconclusive'
                                if not row['stable'] or not row['shader_exercised']
                                else 'Passed'
                                if row['passed']
                                else 'Different outputs'
                            )
                            view_label = row['id'] + (
                                ' / frame ' + str(row['temporal_frame_index']) if 'temporal_frame_index' in row else ''
                            )
                            cells = (
                                view_label,
                                verdict,
                                ' / '.join(str(p['changed_pixels']) for p in row['probe']),
                                ' / '.join(str(p['failed_channels']) for p in row['candidate']),
                            )
                            for column, value in enumerate(cells):
                                i.table_set_column_index(column)
                                i.text_unformatted(value)
                        i.end_table()
                elif result.get('workload_id') in (
                    'unreal_android_buffer_compute_v1',
                    'unreal_buffer_compute_v1',
                    'unreal_android_texture_compute_v1',
                    'unreal_texture_compute_v1',
                ):
                    texture = 'texture' in result['workload_id']
                    if i.begin_table('quest-buffer-cases', 5, i.TableFlags_.borders | i.TableFlags_.row_bg):
                        for title in (
                            'Case',
                            'Extent / mip' if texture else 'Elements',
                            'Wrong outputs',
                            'Corrupt guards',
                            'Verdict',
                        ):
                            i.table_setup_column(title)
                        i.table_headers_row()
                        for case in result['cases']:
                            i.table_next_row()
                            extent = (
                                str(case['width']) + ' x ' + str(case['height']) + ' / mip ' + str(case['mip_level'])
                                if texture
                                else case['count']
                            )
                            for column, value in enumerate(
                                (
                                    case['id'],
                                    extent,
                                    case['failed_elements'],
                                    case['guard_failures'],
                                    'Passed' if case['passed'] else 'Rejected',
                                )
                            ):
                                i.table_set_column_index(column)
                                i.text_unformatted(str(value))
                        i.end_table()
                elif result.get('shader_type') == 'FCysfRuntimeProbeCS' and result.get('cases'):
                    if i.begin_table('quest-compute-cases', 4, i.TableFlags_.borders | i.TableFlags_.row_bg):
                        for title in ('Element count', 'Guard elements', 'Failed elements + guards', 'CPU oracle'):
                            i.table_setup_column(title)
                        i.table_headers_row()
                        for case in result['cases']:
                            i.table_next_row()
                            for column, value in enumerate(
                                (
                                    case['count'],
                                    case['guard_elements'],
                                    case['failed_elements'],
                                    'Passed' if case['passed'] else 'Rejected',
                                )
                            ):
                                i.table_set_column_index(column)
                                i.text_unformatted(str(value))
                        i.end_table()
                timed = [row for row in result.get('outputs', []) if row.get('statistics')]
                if timed:
                    unstable = sum(row['statistics']['unstable'] for row in timed)
                    if unstable:
                        c.callout(
                            'warning', f'GPU timing unstable: {unstable}/{len(timed)} series. No gain conclusion.'
                        )
                    for row in timed:
                        s = row['statistics']
                        cv = s['cv']
                        i.text_unformatted(
                            f"{row['phase']} / view {row['view']}: median {s['median_us']:.1f} us | CV "
                            + (f'{cv:.1%}' if cv is not None else 'unavailable')
                        )
                _, _ = i.input_text_multiline(
                    'Proof details##quest',
                    json.dumps(result, indent=2, ensure_ascii=False),
                    c.dp2(-1, 400),
                    i.InputTextFlags_.read_only,
                )

        def gui():
            state["frame"] += 1
            if state['frame'] == 2:
                installer.initialized()
            installer.poll()
            if args.check_updates and state['frame'] >= 2 and not installer.busy:
                args.check_updates = False
                safe(installer.open_window)
            desktop.poll()
            if state["job"]:
                state["job"] = runtime.get_job(actor, state["job"]["jobId"])
                job = state["job"]
                if job["state"] in ("Completed", "Failed", "Cancelled") and state["completed"] != job["jobId"]:
                    state["completed"] = job["jobId"]
                    state["log"] += json.dumps(job.get("error") or job.get("progress"), ensure_ascii=False) + "\n"
                    if job["state"] == "Completed":
                        output = job["outputs"]
                        safe(lambda: state.update(memory_result=memory.search(state['memory_query'], limit=50)))
                        is_unreal = (
                            isinstance(output.get('report'), dict) and output['report'].get('mode') == 'unreal_host'
                        )
                        if is_unreal:
                            state['unreal_report'] = output['report']
                            state['unreal_experiment'] = output.get('experiment', state['unreal_experiment'])
                            state['unreal_variant'] = next(
                                (
                                    n
                                    for n, v in enumerate(output['report']['variants'])
                                    if v['id'] == output.get('variant')
                                ),
                                len(output['report']['variants']) - 1,
                            )
                            state['unreal_backend'] = int(
                                'VULKAN' in output['report']['capture']['selection']['shader_format']
                            )
                            state['unreal_feature_level'] = int(
                                'SM5' not in output['report']['capture']['selection']['shader_format']
                            )
                        elif "experiment" in output:
                            state["experiment"] = output["experiment"]
                        if (
                            "report" in output
                            and isinstance(output["report"], dict)
                            and 'variants' in output['report']
                            and not is_unreal
                        ):
                            state["report"] = output["report"]
                            state["variant_index"] = min(state["variant_index"], len(output["report"]["variants"]) - 1)
                        if 'function_definitions' in output.get('report', {}):
                            state['functions_report'] = output['report']
                            if state['functions_pending_query']:
                                state['functions_pending_query'] = False
                                safe(
                                    lambda: submit('functions_query', {'query': state['functions_query'], 'limit': 20})
                                )
                        if 'groups' in output and 'index' in output:
                            state['functions_query_result'] = output
                        if "selected" in output:
                            safe(refresh)
                        if "prompt" in output:
                            if 'selection' in output['prompt']:
                                state['unreal_prompt'] = json.dumps(output, indent=2, ensure_ascii=False)
                                state['unreal_code'] = output['prompt']['source']
                            else:
                                state["prompt"] = json.dumps(output, indent=2, ensure_ascii=False)
                                state["proposal"] = output["prompt"]["source"]
                        if 'shader_types' in output.get('metadata', {}):
                            state['unreal_types'] = output['metadata']['shader_types']
                        if 'debug_dumps' in output.get('metadata', {}):
                            state['unreal_material_index'] = str(Path(output['directory']) / 'material-capture.json')
                        if output.get('metadata', {}).get('kind') == 'CyShaderForge.UnrealCaptureIndex':
                            state['unreal_material_index'] = output['index']
                            state['unreal_jobs_result'] = None
                            state['unreal_job_ids'] = set()
                        if output.get('metadata', {}).get('producer') == 'CyShaderForge.Unreal':
                            state['unreal_capture'] = output['directory']
                        if isinstance(output.get('scene'), str):
                            state['unreal_scene'] = output['scene']
                        if "adapters" in output:
                            state["adapters"] = output["adapters"]
                        if output.get('scope') == 'compilation_only':
                            state['compilation'] = json.dumps(output, indent=2, ensure_ascii=False)
                        if 'capabilities' in output:
                            state['capabilities'] = output['capabilities']
                        if 'jobs' in output and 'index' in output:
                            state['unreal_jobs_result'] = output
                        if 'batch' in output and 'counts' in output:
                            state['unreal_batch_result'] = output
                            state['unreal_batch'] = output['directory']
                        if 'suite' in output and 'plan' in output:
                            state['unreal_suite_result'] = output
                            state['unreal_suite'] = output['directory']
                            state['unreal_backend'] = int(output['plan']['backend'] == 'vulkan')
                            state['unreal_adapter'] = output['plan']['adapter']
                            levels = {
                                row['selection']['shader_format'].endswith('SM6') for row in output['plan']['items']
                            }
                            if len(levels) == 1:
                                state['unreal_feature_level'] = int(levels.pop())
                        if 'campaign' in output and 'plan' in output:
                            state['quest_campaign_result'] = output
                            state['quest_campaign'] = output['directory']
                            state['quest_campaign_preview'] = None
                        if output.get('kind') == 'CyShaderForge.AndroidCampaignPreview':
                            state['quest_campaign_preview'] = output
                            state['quest_campaign'] = output['directory']
                        if 'android' in output.get('metadata', {}) and 'apk' in output.get('metadata', {}):
                            state['quest_result'] = output['metadata']
                            state['quest_proof'] = str(Path(output['directory']) / 'android-proof.json')
                        if output.get('metadata', {}).get('apk_identity'):
                            state['quest_apk'] = output['metadata']['apk']
                        if output.get('validation', {}).get('workload_id') == 'unreal_android_runtime_global_v1':
                            state['quest_result'] = output['validation']['receipt']
                            state['quest_proof'] = str(
                                Path(output['experiment']) / output['validation']['directory'] / 'android-proof.json'
                            )
                        if output.get('validation', {}).get('workload_id') in (
                            'unreal_android_material_scene_v1',
                            'unreal_android_buffer_compute_v1',
                            'unreal_android_texture_compute_v1',
                        ):
                            assessment = output['validation']['assessment']
                            if assessment:
                                state['quest_result'] = {**assessment, **assessment['hardware']}
                    else:
                        state["error"] = json.dumps(job.get("error"), ensure_ascii=False)
            active = bool(state["job"] and state["job"]["state"] not in ("Completed", "Failed", "Cancelled"))
            if state['functions_pending'] and not active:
                state['functions_pending'] = False
                safe(lambda: submit('functions_scan', {'sources': [str(Path(state['project_file']).resolve())]}))
                active = bool(state['job'] and state['job']['state'] not in ('Completed', 'Failed', 'Cancelled'))
            c.heading("CyShaderForge", 1)
            c.text_dim(f"v{app_version} | HLSL / DirectX 12 & Vulkan / CyMCPSDK")
            if c.button(label('Help')) or i.is_key_pressed(i.Key.f1, repeat=False):
                safe(lambda: open_help(state.get('view', 'project'), state['lang']))
            if active:
                job = state["job"]
                c.progress_bar(
                    job["progress"]["percent"] / 100, overlay=job["progress"].get("currentStep", job["state"])
                )
                if c.danger_button(label("Stop")):
                    runtime.cancel(actor, job["jobId"])
            if state["error"]:
                c.callout("error", state["error"])
            if i.begin_tab_bar("main"):
                selected = state['focus']
                for tab, (view, title) in enumerate(VIEWS.items()):
                    flags = i.TabItemFlags_.set_selected if view == selected else 0
                    opened, _ = i.begin_tab_item(label(title), flags=flags)
                    if opened:
                        state['view'] = view
                        if view == selected:
                            state['focus'] = None
                        if tab == 0:
                            draw_project(active)
                        elif tab == 1:
                            draw_variants(active)
                        elif tab == 2:
                            draw_agent(active)
                        elif tab == 3:
                            draw_options()
                        elif tab == 5:
                            draw_unreal(active)
                        elif tab == 6:
                            draw_memory(active)
                        elif tab == 7:
                            draw_unreal_jobs(active)
                        elif tab == 8:
                            draw_unreal_scene_suite(active)
                        elif tab == 9:
                            draw_quest(active)
                        elif tab == 10:
                            draw_quest_campaign(active)
                        elif tab == 11:
                            draw_functions(active)
                        elif tab == 12:
                            assistant.draw(i, c)
                        else:
                            i.begin_disabled(active)
                            if c.button(label('Refresh capabilities')):
                                safe(lambda: submit('capabilities', {**gpu(), 'backend': state['project']['backend']}))
                            i.end_disabled()
                            coverage = state['capabilities']
                            if coverage:
                                c.text_dim(coverage['backend'] + ' | ' + coverage['hardware']['name'])
                                if i.begin_table('coverage', 5, i.TableFlags_.borders | i.TableFlags_.row_bg):
                                    for title in ('Stage', 'Compile', 'Execute', 'Validate', 'Benchmark'):
                                        i.table_setup_column(c.tr(title))
                                    i.table_headers_row()
                                    for row in coverage['stages']:
                                        i.table_next_row()
                                        for col, key in enumerate(
                                            ('stage', 'compilation', 'execution', 'validation', 'benchmark')
                                        ):
                                            i.table_set_column_index(col)
                                            i.text_unformatted(
                                                str(row[key]) if key == 'stage' else c.tr('Yes' if row[key] else 'No')
                                            )
                                    i.end_table()
                                if coverage.get('raster_states'):
                                    i.text_wrapped(
                                        'Raster : jusqu’à 8 cibles, blending et masques par cible, profondeur/stencil, MSAA couleur (selon GPU).'
                                    )
                                    i.text_wrapped(
                                        'Lecture profondeur/stencil : simple échantillon. Résolution couleur séparée du temps GPU du draw.'
                                    )
                                if coverage['hardware'].get('graphics_features', {}).get('mesh'):
                                    i.text_wrapped(
                                        'Mesh / amplification : groupes directs, payloads et ressources du projet ; limites vérifiées sur le GPU.'
                                    )
                                if coverage.get('descriptor_arrays'):
                                    i.text_wrapped(
                                        'Tableaux de descripteurs de taille fixe : buffers, textures, samplers et constantes. Indexation uniforme.'
                                    )
                                if coverage.get('ray_pipeline', {}).get('execution'):
                                    i.text_wrapped(
                                        'Ray tracing dédié : raygeneration, miss, closesthit, anyhit, callable et intersection. Shader tables et AS natives.'
                                    )
                                if coverage.get('compute_sequences'):
                                    i.text_wrapped(
                                        'Compute multipasse : 2 à 16 passes, ressources GPU partagées, temps total et par passe.'
                                    )
                                if coverage.get('ray_query', {}).get('execution'):
                                    i.text_wrapped(
                                        'Ray tracing inline : RayQuery, triangles opaques et instances. Le pipeline dédié se configure avec les exemples Ray tracing.'
                                    )
                                for text in coverage['limits']:
                                    i.text_wrapped(text)
                            else:
                                c.text_dim(c.tr('Compilation does not validate outputs or measure a gain.'))
                        i.end_tab_item()
                i.end_tab_bar()
            if c.begin_section(label("Logs"), False):
                if c.button(label("Copy logs")):
                    i.set_clipboard_text(state["log"])
                i.input_text_multiline("##logs", state["log"], c.dp2(-1, 140), i.InputTextFlags_.read_only)
                c.end_section()
            c.render_notifications()
            runtime.publish_desktop_context(
                project=state["project_file"], experiment=state.get("experiment", ""),
                unreal_experiment=state.get("unreal_experiment", ""),
            )
            if args.smoke_test and state["frame"] >= 12 and (args.tab != 11 or not active):
                runner.app_shall_exit = True

        runner.callbacks.show_gui = gui
        if args.tab == 4:
            safe(lambda: submit('capabilities', {**gpu(), 'backend': state['project']['backend']}))
        try:
            h.run(runner)
        finally:
            desktop.close()
            assistant.close()
            installer.close()
            checkpoint_draft()
        if args.capture:
            image = h.final_app_window_screenshot()
            # imgui-bundle returns a CPU RGB image; the screenshot is only a UI QA artifact.
            import numpy as np
            from PIL import Image

            Image.fromarray(np.asarray(image)).save(args.capture)


if __name__ == "__main__":
    import ctypes
    import faulthandler

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    fault_file = DATA_DIR / "logs/desktop-native.log"
    fault_file.parent.mkdir(parents=True, exist_ok=True)
    fault_stream = fault_file.open("a", encoding="utf-8")
    faulthandler.enable(file=fault_stream)
    try:
        main()
    except Exception:
        log = DATA_DIR / "logs/desktop-error.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        if sys.stderr:
            traceback.print_exc()
        raise
