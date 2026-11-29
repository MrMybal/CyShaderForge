"""Connect the operation catalogue to CyShaderForge business handlers."""

import json
from pathlib import Path
import shutil
from .jobs import Runtime, CyToolError, Principal
from .app_paths import DATA_DIR
from .project import write_json
from .backend import create_backend
from .experiment import create_experiment, add_candidate, report, export_variant
from .history import History, VALID


def create_runtime(data_dir, *, memory_dir=None, function_index_dir=None, **options):
    from .desktop_actions import descriptors
    from .memory import TransformationMemory, experiment_context
    from .function_index import FunctionIndex, automatic

    memory = TransformationMemory(memory_dir)
    functions = FunctionIndex(function_index_dir)
    from .function_library import FunctionLibrary

    function_library = FunctionLibrary(functions.directory / 'library')
    descriptor = json.loads(Path(__file__).with_name("operations.json").read_text(encoding="utf-8"))
    desktop_operations = list(descriptors())
    descriptor['operations'].extend(desktop_operations)
    runtime = Runtime(descriptor, data_dir, **options)
    runtime.configure_inputs(DATA_DIR / "inputs", fields={"candidate": ["source"]})
    backends = {}
    unreal_workers = {}
    android_apps = {}

    def recipe(p):
        value = p.get('transformation')
        if not value:
            return None
        value = memory.check(value)
        with History(Path(p['experiment']), writable=False) as h:
            current = experiment_context(h)
        if any(current.get(k) != v for k, v in value['scope'].items()):
            raise ValueError('Transformation scope does not match this experiment')
        return value

    def remember(context, p, variant, pattern=None):
        context.log('Saving transformation evidence: ' + variant)
        return memory.record(p['experiment'], variant, pattern)

    def attempt(context, p, operation, pattern):
        with History(Path(p['experiment']), writable=False) as h:
            previous = {v['id'] for v in h.variants()}
        try:
            return operation()
        except Exception:
            # A timeout/cancellation may raise after saving its terminal history node.
            # Keep that evidence without replacing the original execution error.
            try:
                with History(Path(p['experiment']), writable=False) as h:
                    retained = [
                        v['id']
                        for v in h.variants()
                        if v['id'] not in previous and v['parent'] and v['status'] != 'evaluating'
                    ]
                for vid in retained:
                    remember(context, p, vid, pattern)
            except Exception as exc:
                context.log('Memory import pending; retain experiment and retry memory_record: ' + str(exc))
            raise

    def backend(context, p):
        requested = p.get("backend") or "auto"
        if requested == "auto":
            if p.get("project"):
                from .project import load_project

                requested = load_project(Path(p["project"]))["backend"]
            elif p.get("experiment"):
                with History(Path(p["experiment"]), writable=False) as history:
                    requested = history.setting("project")["backend"]
            else:
                requested = "d3d12"
        key = (
            p.get("adapter", 0),
            p.get("worker_timeout", 60),
            p.get("debug", False),
            requested,
            p.get('execution_target', 'desktop'),
            p.get('android_device', ''),
        )
        if key not in backends:
            b = create_backend(
                key[3], adapter=key[0], timeout=key[1], debug=key[2], execution_target=key[4], android_device=key[5]
            )
            import hashlib

            ident = (
                f"{key[3]}-{key[0]}-{key[1]}-{int(key[2])}-{key[4]}-" + hashlib.sha256(key[5].encode()).hexdigest()[:16]
            )
            runtime.register_worker("gpu-" + ident, b.gpu)
            runtime.register_worker("compiler-" + ident, b.compiler)
            backends[key] = b
        return backends[key]

    def devices(context, p):
        return {"adapters": backend(context, p).probe()}

    def capabilities(context, p):
        from .capabilities import describe

        b = backend(context, p)
        devices = b.probe()
        index = p.get('adapter', 0)
        if index >= len(devices):
            raise ValueError('Hardware adapter index unavailable')
        return {
            'capabilities': b.capabilities(devices[index])
            if hasattr(b, 'capabilities')
            else describe(b.id, devices[index])
        }

    def functions_scan(context, p):
        from .function_index import scan

        result = scan(functions, p['sources'], context=p.get('context'), cancellation=context.cancellation)
        file = context.path('function-analysis.json')
        write_json(file, result)
        return {'index': str(functions.path), 'report': result, 'report_file': str(file)}

    def functions_query(context, p):
        return functions.query(
            p.get('query', ''), limit=p.get('limit', 20), minimum_similarity=p.get('minimum_similarity', 0.85)
        )

    def functions_plan(context, p):
        from .function_campaign import plan

        result = plan(functions, p['sources'], roots=p.get('roots') or None, cancellation=context.cancellation)
        file = context.path('function-campaign.json')
        write_json(file, result)
        return {'report': result, 'report_file': str(file)}

    def functions_record(context, p):
        return function_library.record(p['experiment'], p['variant'], p['function_id'], p['contract'])

    def functions_library_query(context, p):
        return function_library.query(p.get('function_id', ''))

    def functions_apply(context, p):
        return function_library.apply(p['key'], p['source'], p['destination'])

    def functions_fixture(context, p):
        from .function_fixture import prepare

        return {
            'report': prepare(
                p['source'],
                p['function_id'],
                p['destination'],
                rows=p.get('rows', 1024),
                seed=p.get('seed', 755031),
                domains=p.get('domains'),
            )
        }

    def spirv_inspect(context, p):
        from .spirv_metrics import inspect, compare

        result = inspect(p['artifact'], p.get('encoding', 'spv'))
        if p.get('reference'):
            result = compare(inspect(p['reference'], p.get('reference_encoding', 'spv')), result)
        return {'report': result}

    def compile_project(context, p):
        from .project import snapshot, digest

        root = context.path('compiled/project/project.cysf.json').parent.parent
        project = snapshot(Path(p['project']).resolve(), root / 'project')
        automatic(functions, context, root / 'functions.json', project=project, source_root=root / 'project')
        b = backend(context, p)
        if b.id != project['backend']:
            raise ValueError('Project/backend mismatch')
        compiled = b.compile(context, project, root / 'project', root / 'shader.bin')

        def portable(value):
            if isinstance(value, dict):
                return {k: portable(v) for k, v in value.items()}
            if isinstance(value, list):
                return [portable(v) for v in value]
            if isinstance(value, str) and (value.startswith(str(root) + '\\') or value.startswith(str(root) + '/')):
                return str(Path(value).relative_to(root)).replace('\\', '/')
            return value

        write_json(root / 'compilation.json', portable({k: v for k, v in compiled.items() if k != 'project'}))
        write_json(
            root / 'scope.json',
            {'scope': 'compilation_only', 'validated': False, 'benchmarked': False, 'environment': b.environment()},
        )
        destination = Path(p['destination']) if p.get('destination') else root
        if destination != root:
            if destination.exists():
                raise ValueError('Compilation export destination already exists')
            shutil.copytree(root, destination)
        return {
            'directory': str(destination),
            'artifact': str(destination / 'shader.bin'),
            'format': compiled['format'],
            'compile_ms': compiled.get('compile_ms_total', compiled['compile_ms']),
            'scope': 'compilation_only',
            'validated': False,
            'benchmarked': False,
        }

    def run(context, p):
        # A project is a bundle, not a lone JSON file: snapshot declared companions atomically into this job.
        selected_backend = backend(context, p)
        from .project import load_project

        if load_project(Path(p["project"]))["backend"] != selected_backend.id:
            raise ValueError(
                "Requested backend differs from project.backend; create a separate project/experiment for each backend"
            )
        root = create_experiment(
            context,
            Path(p["project"]),
            selected_backend,
            p.get("conditions", "Unspecified load/power/thermal conditions"),
            function_index=functions,
        )
        return {"experiment": str(root), "report": report(root)}

    def candidate(context, p):
        pattern = recipe(p)
        code = Path(p["source"]).read_text(encoding="utf-8-sig")
        metadata = (
            {'provider': 'manual', 'strategy': pattern['strategy'], 'transformation': pattern} if pattern else None
        )
        vid = attempt(
            context,
            p,
            lambda: add_candidate(
                context,
                p["experiment"],
                backend(context, p),
                code,
                p.get("parent") or None,
                metadata,
                function_index=functions,
            ),
            pattern,
        )
        remember(context, p, vid, pattern)
        return {"experiment": p["experiment"], "variant": vid, "report": report(Path(p["experiment"]))}

    def search(context, p):
        from .optimize import optimize

        ids = optimize(
            context,
            p["experiment"],
            backend(context, p),
            iterations=p["iterations"],
            parent=p.get("parent") or None,
            strategies=p.get("strategies") or None,
            url=p.get("url") or None,
            model=p.get("model") or None,
            timeout=p.get("llm_timeout", 120),
            memory=memory,
            function_index=functions,
            function_library=function_library,
        )
        return {"experiment": p["experiment"], "variants": ids, "report": report(Path(p["experiment"]))}

    def inspect(context, p):
        return {"report": report(Path(p["experiment"]))}

    def prepare(context, p):
        from .strategies import build_prompt

        with History(Path(p["experiment"]), writable=False) as h:
            parent = p.get("parent") or h.setting("selected")
            record = h.get(parent)
            if record["status"] not in VALID:
                raise ValueError("Parent must be validated")
            project = h.setting("project")
            directory = h.source_dir(parent)
            code = (directory / project["source"]["file"]).read_text(encoding="utf-8")
            from .pipeline import source_files

            deps = {
                f: (directory / f).read_text(encoding="utf-8-sig")
                for f in source_files(project)
                if f != project['source']['file']
            }
            feedback = [{"variant": v["id"], "status": v["status"], "reason": v["reason"]} for v in h.variants()[-5:]]
            remembered = memory.hints(p['experiment'], p['strategy'], code)
            prompt = build_prompt(
                project, code, h.setting("environment")["hardware"], p["strategy"], feedback, deps, remembered['target']
            )
            prompt['function_reuse'] = automatic(
                functions, context, context.path('functions.json'), project=project, source_root=directory
            )
            prompt['transformation_memory'] = remembered
            prompt['function_replacements'] = function_library.hints(code, remembered['target'])
            return {"parent": parent, "configuration_id": h.setting("configuration_id"), "prompt": prompt}

    def propose(context, p):
        pattern = recipe(p)
        metadata = {
            "provider": p.get("provider", "external-mcp-sdk"),
            "model": p.get("model", "unspecified"),
            "strategy": p.get("strategy", "manual"),
            "changes": p.get("changes", ""),
        }
        if pattern:
            metadata.update(transformation=pattern, strategy=pattern['strategy'])
        vid = attempt(
            context,
            p,
            lambda: add_candidate(
                context,
                p["experiment"],
                backend(context, p),
                p["code"],
                p.get("parent") or None,
                metadata,
                function_index=functions,
            ),
            pattern,
        )
        remember(context, p, vid, pattern)
        return {"experiment": p["experiment"], "variant": vid, "report": report(Path(p["experiment"]))}

    def select(context, p):
        with History(Path(p["experiment"])) as h:
            if h.get(p["variant"])["status"] not in VALID:
                raise ValueError("Select a validated variant")
            h.set("selected", p["variant"])
        return {"selected": p["variant"]}

    def export(context, p):
        destination = Path(p["destination"]) if p.get("destination") else context.path("export")
        saved = export_variant(Path(p["experiment"]), destination, p.get("variant") or None)
        return {"directory": str(saved), "report": str(saved / "report.json")}

    def unreal_import(context, p):
        from . import unreal

        result = unreal.create(context, p['capture'], p.get('destination') or None)
        automatic(functions, context, Path(result['experiment']) / 'functions.json', unreal_root=result['experiment'])
        return result

    def unreal_inspect(context, p):
        from . import unreal

        return {'report': unreal.report(p['experiment'])}

    def unreal_prepare(context, p):
        from . import unreal

        result = unreal.prepare(p['experiment'], p.get('parent') or None, p.get('strategy', 'redundant_math'))
        result['prompt']['function_reuse'] = automatic(
            functions, context, context.path('functions.json'), unreal_root=p['experiment'], parent=result['parent']
        )
        with History(Path(p['experiment']), writable=False) as h:
            code = (h.source_dir(result['parent']) / 'source.hlsl').read_text(encoding='utf-8-sig')
        if p.get('scene'):
            from .unreal_scene import load, resident

            scene = load(p['scene'])
            target = resident(scene, result['prompt']['selection'])
            if scene['engine_version'] != result['prompt']['engine_version']:
                raise ValueError('Scene engine build differs from shader capture')
            result['prompt']['scene_context'] = {
                'description': scene,
                'resident_output_hash': target,
                'validation': 'Requires a separately compiled deliberately different probe visible in every camera or UI dimension/tint case; final RGBA outputs only',
            }
        result['prompt']['transformation_memory'] = memory.hints(
            p['experiment'], p.get('strategy', 'redundant_math'), code
        )
        result['prompt']['function_replacements'] = function_library.hints(
            code, result['prompt']['transformation_memory']['target']
        )
        result['prompt']['target'] = result['prompt']['transformation_memory']['target_guidance']
        return result

    def get_unreal_worker(p):
        from .unreal_native_worker import UnrealNativeWorker
        import sys

        timeout = p.get('worker_timeout', 300)
        if timeout not in unreal_workers:
            worker = UnrealNativeWorker(
                [sys.executable, str(Path(__file__).with_name('unreal_worker.py'))], idle_timeout=timeout
            )
            runtime.register_worker('unreal-' + str(timeout), worker)
            unreal_workers[timeout] = worker
        return unreal_workers[timeout]

    def unreal_propose(context, p):
        from . import unreal

        pattern = recipe(p)
        metadata = {
            'provider': p.get('provider', 'external-mcp-sdk'),
            'changes': p.get('changes', ''),
            'strategy': pattern['strategy'] if pattern else p.get('strategy', 'manual'),
        }
        if pattern:
            metadata['transformation'] = pattern
        result = attempt(
            context,
            p,
            lambda: unreal.propose(
                context,
                p['experiment'],
                p['code'],
                get_unreal_worker(p),
                p['engine_root'],
                p['host_project'],
                p.get('parent') or None,
                metadata,
                function_index=functions,
            ),
            pattern,
        )
        remember(context, p, result['variant'], pattern)
        return result

    def memory_record(context, p):
        pattern = recipe(p)
        with History(Path(p['experiment']), writable=False) as h:
            pattern = pattern or h.get(p['variant'])['metadata'].get('transformation')
        return memory.record(p['experiment'], p['variant'], pattern)

    def memory_search(context, p):
        return memory.search(p.get('query', ''), p.get('strategy', ''), p.get('context'), p.get('limit', 5))

    def memory_export(context, p):
        return memory.export(p['destination'], p.get('outcomes'))

    def unreal_capture(context, p):
        destination = (
            Path(p['destination']).resolve()
            if p.get('destination')
            else context.path('unreal-output-anchor').with_name('unreal-capture')
        )
        actions = {
            'catalog': 'Catalog',
            'assets': 'InspectAssets',
            'material_target': 'CaptureMaterialTarget',
            'global': 'ExportGlobal',
            'material': 'CaptureMaterial',
            'debug_dump': 'ImportDebug',
            'global_demo': 'Smoke',
            'material_demo': 'MaterialSmoke',
            'material_fixture': 'MaterialFixture',
            'material_parameters_fixture': 'MaterialParametersFixture',
            'material_texture_fixture': 'MaterialTextureFixture',
            'material_mips_fixture': 'MaterialMipFixture',
            'material_trilinear_fixture': 'MaterialTrilinearFixture',
            'material_array_fixture': 'MaterialArrayFixture',
        }
        request = {
            k: v
            for k, v in p.items()
            if k
            not in (
                'engine_root',
                'host_project',
                'destination',
                'worker_timeout',
                'kind',
                'material_inputs',
                'material_texture_inputs',
            )
        }
        if p.get('material_inputs') is not None:
            if p['kind'] != 'material_parameters_fixture':
                raise ValueError('Custom material inputs require material_parameters_fixture')
            from .unreal_material_inputs import validate

            validate(p['material_inputs'])
        if p.get('material_texture_inputs') is not None:
            if p['kind'] not in (
                'material_texture_fixture',
                'material_mips_fixture',
                'material_trilinear_fixture',
                'material_array_fixture',
            ):
                raise ValueError('Custom texture inputs require a texture fixture')
            from .unreal_material_texture import validate

            validate(p['material_texture_inputs'])
            expected_oracles = {
                'material_texture_fixture': 'point_texture_emissive_v1',
                'material_mips_fixture': 'bilinear_mip_emissive_grid16_v1',
                'material_trilinear_fixture': 'trilinear_emissive_coarse_grid4_v1',
                'material_array_fixture': 'point_array_emissive_v1',
            }
            if p['material_texture_inputs']['oracle'] != expected_oracles[p['kind']]:
                raise ValueError('Texture input profile differs from fixture kind')
        material_context = None
        if p['kind'] == 'debug_dump' and p.get('source', '').endswith('.json'):
            from .unreal import describe_debug_dump
            from .project import confined
            import json

            index_file = Path(p['source']).resolve()
            index = json.loads(index_file.read_text(encoding='utf-8-sig'))
            jobs = [
                describe_debug_dump(confined(index_file.parent, row['file']), row['origin'], index)
                for row in index['debug_dumps']
            ]
            choices = [
                job
                for job in jobs
                if all(
                    not p.get(key) or p[key] == job.get(key, '')
                    for key in ('shader_type', 'stage', 'family', 'vertex_factory', 'shader_pipeline')
                )
                and job['permutation'] == p.get('permutation', 0)
            ]
            if len(choices) != 1:
                raise ValueError('Select exactly one captured material job by shader_type, stage and permutation')
            request.update(choices[0])
            if choices[0]['shader_type'] in (
                'FCysfMaterialPreviewPS',
                'FCysfMaterialTexturePS',
                'FCysfMaterialMipPS',
                'FCysfMaterialTrilinearPS',
                'FCysfMaterialArrayPS',
            ):
                material_context = index.get('material_context')
        request.update(
            engine=str(Path(p['engine_root']).resolve()),
            host_project=str(Path(p['host_project']).resolve()),
            destination=str(destination),
            action=actions[p['kind']],
        )
        response = get_unreal_worker(p).run(context, request)
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Unreal capture failed'))
        if p['kind'] == 'material_parameters_fixture':
            from .unreal_material_inputs import validate, ASSET
            from .project import write_json

            state = response['result']['material_context']
            if state['asset_path'] != ASSET:
                raise ValueError('Unexpected parameterized material fixture asset')
            state['input_suite'] = validate(p.get('material_inputs', state['input_suite']))
            write_json(Path(response['directory']) / 'material-capture.json', response['result'])
        if p['kind'] in (
            'material_texture_fixture',
            'material_mips_fixture',
            'material_trilinear_fixture',
            'material_array_fixture',
        ):
            from .unreal_material_texture import validate, ASSETS, resources
            from .project import write_json

            state = response['result']['material_context']
            if (
                state['asset_path']
                != dict(
                    zip(
                        (
                            'material_texture_fixture',
                            'material_mips_fixture',
                            'material_trilinear_fixture',
                            'material_array_fixture',
                        ),
                        ASSETS,
                    )
                )[p['kind']]
            ):
                raise ValueError('Unexpected textured Material fixture asset')
            state['input_suite'] = validate(p.get('material_texture_inputs', state['input_suite']))
            resources(response['directory'], state)
            write_json(Path(response['directory']) / 'material-capture.json', response['result'])
        if p['kind'] == 'material_demo':
            from .unreal_raster import verify_material_demo

            verify_material_demo(response['directory'], response['result'])
        if material_context:
            from .unreal import attach_material_context

            response['result'] = attach_material_context(response['directory'], material_context, index_file.parent)
        return {'directory': response['directory'], 'metadata': response['result'], 'log': response['log']}

    def unreal_export(context, p):
        from . import unreal

        return unreal.export(p['experiment'], p['destination'])

    def unreal_capture_set(context, p):
        from .unreal_sets import capture_set

        destination = p.get('destination') or context.path('selection-anchor').with_name('unreal-selection')
        return capture_set(
            context, p['selections'], destination, get_unreal_worker(p), p['engine_root'], p['host_project']
        )

    def unreal_stage(context, p):
        from . import unreal

        return unreal.stage(
            p['experiment'], p['variant'], p['destination'], validation_id=p.get('validation_id') or None
        )

    def unreal_override_install(context, p):
        from .unreal_overrides import install

        response = get_unreal_worker(p).run(
            context,
            {
                'action': 'Catalog',
                'engine': p['engine_root'],
                'host_project': p['host_project'],
                'destination': str(context.path('override-anchor').with_name('override-preflight')),
            },
        )
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Override host preflight failed'))
        if not response['result'].get('engine_hooks_compiled'):
            raise ValueError(
                'This host plugin has no compiled RenderCore hooks. Build the source-engine extension before installing active cook overrides; the installed engine has not been modified.'
            )
        from .unreal_overrides import package

        manifest, _ = package(p['package'])
        for row in manifest['overrides']:
            build = row.get('compiler_context', {})
            if any(
                not build.get(key) or build[key] != response['result'].get(key)
                for key in ('engine_build_sha256', 'rendercore_sha256')
            ):
                raise ValueError(
                    'Override compiler build differs from the host; recapture and revalidate with its exact Build.version and RenderCore binary'
                )
        return install(p['package'], p['host_project'], response['result']['engine_version'])

    def unreal_override_rollback(context, p):
        from .unreal_overrides import rollback

        return rollback(p['host_project'], p['transaction'])

    def unreal_cook(context, p):
        from .unreal_cook import validate_request

        validate_request(p)
        worker = get_unreal_worker(p)
        response = worker.run(
            context,
            {
                'action': 'Catalog',
                'engine': p['engine_root'],
                'host_project': p['host_project'],
                'destination': str(context.path('cook-preflight-anchor').with_name('cook-preflight')),
            },
        )
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Cook host preflight failed'))
        if not response['result'].get('engine_hooks_compiled'):
            raise ValueError(
                'Audited cooking requires compiled RenderCore hooks; use a private source-engine build with the CyShaderForge extension'
            )
        destination = (
            Path(p['destination']).resolve()
            if p.get('destination')
            else context.path('cook-anchor').with_name('unreal-cook')
        )
        response = worker.run(
            context,
            {
                'action': 'Cook',
                'engine': p['engine_root'],
                'host_project': p['host_project'],
                'destination': str(destination),
                'maps': p['maps'],
                'capture_filter': p.get('capture_filter', ''),
                'required_contexts': p.get('required_contexts', []),
                'target_platform': p.get('target_platform', 'Windows'),
                # Leave the outer application worker time to release the cooker and its children.
                'timeout_seconds': max(1, p.get('worker_timeout', 300) - 10),
            },
        )
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Unreal cook failed'))
        return {'directory': response['directory'], 'metadata': response['result'], 'log': response['log']}

    def unreal_runtime_run(context, p):
        destination = (
            Path(p['destination']).resolve()
            if p.get('destination')
            else context.path('runtime-anchor').with_name('unreal-runtime')
        )
        response = get_unreal_worker(p).run(context, {'action': 'RuntimeProbe', **p, 'destination': str(destination)})
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Unreal runtime probe failed'))
        return {'directory': response['directory'], 'metadata': response['result'], 'log': response['log']}

    def unreal_workloads(context, p):
        from .unreal_validation import workloads

        return workloads(p.get('experiment') or None)

    def get_android_app_worker(p):
        from .unreal_android_process import AndroidUnrealWorker

        key = (p.get('android_device', ''), p.get('worker_timeout', 300))
        if key not in android_apps:
            worker = AndroidUnrealWorker(device=key[0], timeout=key[1])
            import hashlib

            runtime.register_worker('unreal-android-' + hashlib.sha256(str(key).encode()).hexdigest()[:24], worker)
            android_apps[key] = worker
        return android_apps[key]

    def unreal_android_run(context, p):
        destination = p.get('destination') or str(context.path('android-proof-anchor').with_name('android-proof'))
        response = get_android_app_worker(p).run(context, {**p, 'destination': destination})
        if not response.get('ok'):
            raise CyToolError(response.get('code', 'AndroidError'), response.get('error', 'Android harness failed'))
        return {'directory': response['directory'], 'metadata': response['result'], 'log': response['log']}

    def unreal_android_validate(context, p):
        from .unreal_android_validation import validate

        result = validate(
            context,
            p['experiment'],
            p.get('variant'),
            p['baseline_apk'],
            p['candidate_apk'],
            lambda: get_android_app_worker(p),
        )
        with History(Path(p['experiment']), writable=False) as h:
            node = h.get(result['variant'])
        if node['parent']:
            remember(context, p, result['variant'], node['metadata'].get('transformation'))
        return result

    def unreal_android_scene_validate(context, p):
        from .unreal_android_material import validate

        result = validate(
            context,
            p['experiment'],
            p.get('variant'),
            p['probe_variant'],
            p['apk'],
            p['map'],
            p['material'],
            lambda: get_android_app_worker(p),
            xr=p.get('xr', False),
            channel_tolerance=p.get('channel_tolerance', 1),
            probe_min_pixels=p.get('probe_min_pixels', 16),
            scene_plan=p.get('scene_plan'),
        )
        with History(Path(p['experiment']), writable=False) as h:
            node = h.get(result['variant'])
        if node['parent']:
            remember(context, p, result['variant'], node['metadata'].get('transformation'))
        return result

    def unreal_android_buffer_validate(context, p):
        from .unreal_android_buffer import validate

        result = validate(
            context, p['experiment'], p.get('variant'), p['apk'], p['compute_plan'], lambda: get_android_app_worker(p)
        )
        with History(Path(p['experiment']), writable=False) as h:
            node = h.get(result['variant'])
        if node['parent']:
            remember(context, p, result['variant'], node['metadata'].get('transformation'))
        return result

    def unreal_android_package(context, p):
        destination = p.get('destination') or str(context.path('apk-anchor').with_name('android-package'))
        response = get_unreal_worker(p).run(context, {'action': 'AndroidPackage', **p, 'destination': destination})
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Android packaging failed'))
        return {'directory': response['directory'], 'metadata': response['result'], 'log': response['log']}

    def unreal_android_texture_validate(context, p):
        from .unreal_android_texture import validate

        result = validate(
            context, p['experiment'], p.get('variant'), p['apk'], p['compute_plan'], lambda: get_android_app_worker(p)
        )
        with History(Path(p['experiment']), writable=False) as h:
            node = h.get(result['variant'])
        if node['parent']:
            remember(context, p, result['variant'], node['metadata'].get('transformation'))
        return result

    def unreal_android_campaign_create(context, p):
        from .unreal_android_campaign import create

        destination = p.get('destination') or context.path('campaign-anchor').with_name('unreal-android-campaign')
        return create(p['items'], destination)

    def unreal_android_campaign_run(context, p):
        from .unreal_android_campaign import run

        result = run(
            context,
            p['campaign'],
            lambda: get_android_app_worker(p),
            max_items=p.get('max_items', 16),
            retry_errors=p.get('retry_errors', False),
        )
        for row, item in zip(result['plan']['items'], result['campaign']['items']):
            if (
                item['state'] in ('passed', 'rejected_outputs', 'inconclusive')
                and row['variant'] != row['request']['baseline']['variant']
            ):
                memory.record(Path(result['directory']) / row['experiment'], row['variant'])
        return result

    def unreal_android_campaign_inspect(context, p):
        from .unreal_android_campaign import inspect

        return inspect(p['campaign'])

    def unreal_android_campaign_preview(context, p):
        from .unreal_android_campaign import preview

        return preview(p['campaign'], max_items=p.get('max_items', 16), retry_errors=p.get('retry_errors', False))

    def unreal_android_campaign_export(context, p):
        from .unreal_android_campaign import export

        return export(p['campaign'], p['destination'])

    def unreal_scene_fixture(context, p):
        from .unreal_scene import load

        destination = (
            Path(p['destination']).resolve()
            if p.get('destination')
            else context.path('scene-anchor').with_name('unreal-scene')
        )
        response = get_unreal_worker(p).run(
            context,
            {
                'action': {
                    'surface': 'SceneFixture',
                    'lit': 'LitSceneFixture',
                    'post_process': 'PostProcessSceneFixture',
                    'post_process_uv': 'PostProcessUVSceneFixture',
                }[p.get('kind', 'surface')],
                'engine': p['engine_root'],
                'host_project': p['host_project'],
                'destination': str(destination),
                'backend': p.get('backend', 'd3d12'),
                'adapter': p.get('adapter', 0),
                'feature_level': p.get('feature_level', 'sm6'),
            },
        )
        if not response.get('ok'):
            raise ValueError(response.get('error', 'Scene fixture failed'))
        load(destination / 'scene.json')
        return {
            'directory': str(destination),
            'scene': str(destination / 'scene.json'),
            'index': str(destination / 'material-capture.json'),
            'metadata': response['result'],
            'log': response['log'],
        }

    def unreal_scene_inspect(context, p):
        from .unreal_scene import inspect

        return inspect(p['scene'])

    def unreal_scene_export(context, p):
        from .unreal_scene import export

        return export(p['scene'], p['destination'])

    def unreal_scene_capture(context, p):
        from .unreal_scene import capture

        destination = (
            Path(p['destination']).resolve()
            if p.get('destination')
            else context.path('scene-anchor').with_name('unreal-scene')
        )
        return capture(
            context,
            p['plan'],
            destination,
            get_unreal_worker(p),
            p['engine_root'],
            p['host_project'],
            backend=p.get('backend', 'd3d12'),
            adapter=p.get('adapter', 0),
            feature_level=p.get('feature_level', 'sm6'),
        )

    def unreal_scene_validate(context, p):
        from .unreal_scene import validate

        result = validate(
            context,
            p['experiment'],
            p.get('variant'),
            p['probe_variant'],
            p['scene'],
            get_unreal_worker(p),
            p['engine_root'],
            p['host_project'],
            backend=p.get('backend', 'd3d12'),
            adapter=p.get('adapter', 0),
        )
        remember(context, p, result['variant'])
        return result

    def unreal_scene_suite_create(context, p):
        from .unreal_scene_suite import create

        destination = p.get('destination') or context.path('suite-anchor').with_name('unreal-scene-suite')
        return create(p['items'], destination, backend=p.get('backend', 'd3d12'), adapter=p.get('adapter', 0))

    def unreal_scene_suite_run(context, p):
        from .unreal_scene_suite import run

        result = run(
            context,
            p['suite'],
            get_unreal_worker(p),
            p['engine_root'],
            p['host_project'],
            max_items=p.get('max_items', 16),
            retry_errors=p.get('retry_errors', False),
        )
        for row, item in zip(result['plan']['items'], result['suite']['items']):
            if item['state'] in ('passed', 'rejected_outputs', 'inconclusive'):
                experiment = Path(result['directory']) / row['experiment']
                with History(experiment, writable=False) as h:
                    is_reference = row['variant'] == h.setting('baseline')
                if not is_reference:
                    memory.record(experiment, row['variant'])
        return result

    def unreal_scene_suite_inspect(context, p):
        from .unreal_scene_suite import inspect

        return inspect(p['suite'])

    def unreal_scene_suite_export(context, p):
        from .unreal_scene_suite import export

        return export(p['suite'], p['destination'])

    def unreal_jobs(context, p):
        from .unreal_jobs import inventory

        return inventory(p['source'], **{k: v for k, v in p.items() if k != 'source'})

    def unreal_compile_batch(context, p):
        from .unreal_compile_batch import run

        destination = p.get('destination') or context.path('native-batch-anchor').with_name('native-batch')
        return run(
            context,
            get_unreal_worker(p),
            p['source'],
            p['engine_root'],
            p['host_project'],
            destination,
            function_index=functions,
        )

    def unreal_batch_create(context, p):
        from .unreal_jobs import create_batch

        destination = p.get('destination') or context.path('batch-anchor').with_name('unreal-batch')
        return create_batch(p['source'], p['job_ids'], destination)

    def unreal_batch_run(context, p):
        from .unreal_jobs import run

        return run(
            context,
            p['batch'],
            get_unreal_worker(p),
            p['engine_root'],
            p['host_project'],
            max_jobs=p.get('max_jobs', 64),
            retry_errors=p.get('retry_errors', False),
        )

    def unreal_batch_inspect(context, p):
        from .unreal_jobs import inspect

        return inspect(p['batch'])

    def unreal_batch_export(context, p):
        from .unreal_jobs import export

        return export(p['batch'], p['destination'])

    def unreal_validate(context, p):
        from .unreal_validation import validate

        result = validate(
            context,
            p['experiment'],
            p.get('variant'),
            get_unreal_worker(p),
            p['engine_root'],
            p['host_project'],
            workload=p.get('workload', 'auto'),
            backend=p.get('backend', 'd3d12'),
            adapter=p.get('adapter', 0),
        )
        with History(Path(p['experiment']), writable=False) as h:
            node = h.get(result['variant'])
        if node['parent']:
            remember(context, p, result['variant'], node['metadata'].get('transformation'))
        return result

    def workspace_context(context, _):
        with runtime.condition:
            if runtime.desktop_context is None:
                return {'mode': 'headless'}
            actor = Principal(context.job['clientId'])
            selected = {}
            for key, value in runtime.desktop_context.items():
                if value:
                    runtime.check_path(actor, Path(value).resolve())
                    selected[key] = value
            return {'mode': 'desktop', **selected}

    handlers = {
        'workspace_context': workspace_context,
        "devices": devices,
        "capabilities": capabilities,
        "functions_scan": functions_scan,
        "functions_query": functions_query,
        "compile": compile_project,
        "run": run,
        "candidate": candidate,
        "prepare": prepare,
        "propose": propose,
        "optimize": search,
        "inspect": inspect,
        "select": select,
        "export": export,
        'functions_plan': functions_plan,
        'functions_record': functions_record,
        'functions_library': functions_library_query,
        'functions_apply': functions_apply,
        'functions_fixture': functions_fixture,
        'spirv_inspect': spirv_inspect,
        'unreal_android_campaign_create': unreal_android_campaign_create,
        'unreal_android_campaign_run': unreal_android_campaign_run,
        'unreal_android_campaign_inspect': unreal_android_campaign_inspect,
        'unreal_android_campaign_export': unreal_android_campaign_export,
        'unreal_android_campaign_preview': unreal_android_campaign_preview,
        'unreal_android_buffer_validate': unreal_android_buffer_validate,
        'unreal_android_texture_validate': unreal_android_texture_validate,
        'unreal_capture_set': unreal_capture_set,
        'unreal_android_run': unreal_android_run,
        'unreal_android_package': unreal_android_package,
        'unreal_android_validate': unreal_android_validate,
        'unreal_android_scene_validate': unreal_android_scene_validate,
        'memory_record': memory_record,
        'memory_search': memory_search,
        'memory_export': memory_export,
        'unreal_workloads': unreal_workloads,
        'unreal_validate': unreal_validate,
        'unreal_scene_fixture': unreal_scene_fixture,
        'unreal_scene_capture': unreal_scene_capture,
        'unreal_scene_inspect': unreal_scene_inspect,
        'unreal_scene_validate': unreal_scene_validate,
        'unreal_scene_export': unreal_scene_export,
        'unreal_scene_suite_create': unreal_scene_suite_create,
        'unreal_scene_suite_run': unreal_scene_suite_run,
        'unreal_scene_suite_inspect': unreal_scene_suite_inspect,
        'unreal_scene_suite_export': unreal_scene_suite_export,
        'unreal_compile_batch': unreal_compile_batch,
        'unreal_jobs': unreal_jobs,
        'unreal_batch_create': unreal_batch_create,
        'unreal_batch_run': unreal_batch_run,
        'unreal_batch_inspect': unreal_batch_inspect,
        'unreal_batch_export': unreal_batch_export,
        'unreal_capture': unreal_capture,
        'unreal_import': unreal_import,
        'unreal_inspect': unreal_inspect,
        'unreal_prepare': unreal_prepare,
        'unreal_propose': unreal_propose,
        'unreal_export': unreal_export,
        'unreal_stage': unreal_stage,
        'unreal_override_install': unreal_override_install,
        'unreal_override_rollback': unreal_override_rollback,
        'unreal_cook': unreal_cook,
        'unreal_runtime_run': unreal_runtime_run,
    }

    def estimate(p, _backend, _model):
        # Conservative private-workspace estimate, not a claim about native VRAM usage.
        from .project import load_project

        if p.get("project"):
            project = load_project(Path(p["project"]))
        else:
            with History(Path(p["experiment"]), writable=False) as history:
                project = history.setting("project")
        from .resources import byte_size
        from .pipeline import graphics, output_resources

        count = max((c["count"] for c in project["tests"]), default=0)
        resources = len(project["resources"])
        described = [*project['resources'], *([output_resources(project)[-1]] if graphics(project) else [])]
        case_bytes = {c['id']: sum(byte_size(r, c) for r in described) for c in project['tests']}
        fixture_bytes = sum(case_bytes.values())
        benchmark_bytes = sum(case_bytes[c] for c in project['benchmark']['cases'])
        iterations = p.get("iterations", 1)
        return {
            "ramBytes": 536870912 + max(case_bytes.values(), default=0) * 32,
            "diskBytes": 134217728
            + iterations * (fixture_bytes * 3 + benchmark_bytes * 4 * project["benchmark"]["rounds"]),
        }

    for op, handler in handlers.items():

        def safe(context, p, handler=handler):
            try:
                return handler(context, p)
            except CyToolError:
                raise
            except (ValueError, OSError, KeyError) as exc:
                raise CyToolError("ExperimentError", str(exc), recoverable=True) from exc

        estimator = estimate if op in ("run", "candidate", "propose", "optimize") else None
        if op == 'unreal_compile_batch':
            from .unreal_compile_batch import estimate as native_batch_estimate

            estimator = native_batch_estimate
        runtime.register(op, safe, estimate=estimator)
    for operation in desktop_operations:
        def invoke_desktop(context, args, name=operation['id']):
            return runtime.invoke_desktop(name, args, Principal(context.job['clientId']), context.cancellation.check)

        runtime.register(operation['id'], invoke_desktop)
    return runtime
