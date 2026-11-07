"""Shared one-APK evidence lifecycle for declared native compute resource ABIs."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable
import uuid
from .history import History, utc
from .project import confined, digest, write_json
from .unreal_scene import valid_shader_hash

ROLES = ('baseline', 'candidate', 'restored')


@dataclass(frozen=True)
class ComputeValidation:
    mode: str
    shader: str
    workload: str
    validation_key: str
    plan_validate: Callable
    readback_verify: Callable
    oracle: str
    scope: str
    case_fields: tuple = ('id', 'count', 'passed', 'failed_elements', 'guard_failures')

    @property
    def label(self):
        return self.mode.capitalize()

    def prepare_request(self, history, capture, variant, identity, compute_plan):
        self.plan_validate(compute_plan)
        selection = capture['selection']
        if any(
            selection.get(k) != v
            for k, v in {
                'family': 'global',
                'stage': 'compute',
                'shader_type': self.shader,
                'shader_format': 'SF_VULKAN_ES31_ANDROID',
            }.items()
        ):
            raise ValueError(f'{self.label} workload requires the captured mobile {self.shader} Global shader')
        baseline = history.setting('baseline')
        variant = variant or history.setting('selected')
        request = {
            'schemaVersion': 1,
            'workload_id': self.workload,
            'context_id': capture['context_id'],
            'engine_version': capture['engine_version'],
            'apk': identity,
            'compute_plan': compute_plan,
        }
        nodes = {role: history.get(vid) for role, vid in (('baseline', baseline), ('candidate', variant))}
        for role, node in nodes.items():
            compiled = node['result'].get('compilation', {})
            if (
                node['status'] not in ('compiled', 'host_validated')
                or not compiled.get('compiled')
                or compiled.get('artifact_encoding') != 'uncompressed_rhi_shader_code_v1'
                or not valid_shader_hash(compiled.get('output_hash'), capture['engine_version'])
            ):
                raise ValueError(f'Compile the original and {self.mode} candidate before device validation')
            if compiled['bindings'] != nodes['baseline']['result']['compilation']['bindings']:
                raise ValueError(f'{self.label} candidate resource ABI differs from the original')
            request[role] = {
                'variant': node['id'],
                'source_sha256': node['source_sha256'],
                **{k: compiled[k] for k in ('output_hash', 'artifact_sha256')},
            }
        return request

    def assess(self, directory, request):
        directory = Path(directory)
        proofs = {}
        for role in ROLES:
            folder = directory / role
            expected = request['candidate' if role == 'candidate' else 'baseline']
            checked = self.readback_verify(
                folder / 'readbacks',
                expected_plan=request['compute_plan'],
                expected_output_hash=expected['output_hash'],
            )
            proof = json.loads((folder / 'android-proof.json').read_text(encoding='utf8'))
            if any(proof.get(k) != v for k, v in checked.items()):
                raise ValueError(f'{self.label} proof differs from independently checked raw outputs')
            if (
                proof['engine_version'] != request['engine_version']
                or proof['backend'] != 'Vulkan'
                or proof['apk'] != request['apk']
            ):
                raise ValueError(f'{self.label} engine, backend or APK differs from its compiled request')
            if proof['resident_output_hash'].lower() != request['baseline']['output_hash'].lower():
                raise ValueError(f'Resident {self.mode} shader differs from the original compilation')
            if proofs and any(
                proof.get(k) != proofs['baseline'].get(k)
                for k in ('gpu', 'driver_version', 'android', 'backend', 'apk')
            ):
                raise ValueError(f'{self.label} reference/candidate hardware or APK changed')
            override = proof['runtime_override']
            replacing = role == 'candidate'
            if not override['hooks_compiled'] or override['requested'] != replacing or override['loaded'] != replacing:
                raise ValueError(f'Missing or unexpected {self.mode} runtime substitution')
            if replacing:
                for key, value in {
                    'context_id': request['context_id'],
                    'stage': 'compute',
                    'original_output_hash': request['baseline']['output_hash'],
                    'output_hash': expected['output_hash'],
                    'artifact_sha256': expected['artifact_sha256'],
                }.items():
                    if str(override.get(key)).lower() != str(value).lower():
                        raise ValueError(f'Runtime {self.mode} candidate identity differs from its compilation')
                if override['applied'] < 1 or override.get('request_sha256') != digest(
                    folder / 'runtime-override.json'
                ):
                    raise ValueError(f'{self.label} substitution was not exercised or its request changed')
            elif override['applied'] != 0:
                raise ValueError(f'Original {self.mode} trial unexpectedly used an override')
            proofs[role] = proof
        stable = proofs['baseline']['passed'] and proofs['restored']['passed']
        passed = bool(stable and proofs['candidate']['passed'])
        cases = [{key: row[key] for key in self.case_fields} for row in proofs['candidate']['cases']]
        hardware = {k: proofs['baseline'][k] for k in ('gpu', 'driver_version', 'android', 'backend', 'engine_version')}
        context = {
            'apk_sha256': request['apk']['apk_sha256'],
            'compute_plan_sha256': proofs['baseline']['compute_plan_sha256'],
            'oracle': self.oracle,
        }
        return {
            'schemaVersion': 1,
            'workload_id': self.workload,
            'state': 'inconclusive' if not stable else 'passed' if passed else 'rejected_outputs',
            'passed': passed,
            'stable': bool(stable),
            'cases': cases,
            'hardware': hardware,
            'compute_plan': request['compute_plan'],
            'scene_context': context,
            'benchmarked': False,
            'gain_claim': None,
            'scope': self.scope,
        }

    def verify_record(self, root, capture, node, record):
        directory = confined(Path(root), record['directory'])
        if not record.get('files'):
            raise ValueError(f'{self.label} validation has no retained evidence')
        for name, sha in record['files'].items():
            if digest(confined(directory, name)) != sha:
                raise ValueError(f'{self.label} evidence changed')
        if record['state'] == 'error':
            return
        request = json.loads((directory / 'request.json').read_text(encoding='utf8'))
        with History(Path(root), writable=False) as history:
            if request != self.prepare_request(history, capture, node['id'], request['apk'], request['compute_plan']):
                raise ValueError(f'{self.label} evidence differs from its compiled source/context')
        checked = self.assess(directory, request)
        if checked != record['assessment'] or checked['state'] != record['state']:
            raise ValueError(f'{self.label} assessment changed')

    def validate(self, context, root, variant, apk, compute_plan, worker):
        from . import unreal
        from .unreal_android import inspect_apk

        root = Path(root).resolve()
        self.plan_validate(compute_plan)
        identity = inspect_apk(apk)
        with History(root) as history:
            capture = unreal.verify(history)
            request = self.prepare_request(history, capture, variant, identity, compute_plan)
            variant = request['candidate']['variant']
            directory = root / 'variants' / variant / ('android-' + self.mode + '-' + uuid.uuid4().hex[:12])
            write_json(directory / 'request.json', request)
            record = {
                'id': uuid.uuid4().hex,
                'created': utc(),
                'workload_id': self.workload,
                'directory': directory.relative_to(root).as_posix(),
                'state': 'error',
                'files': {},
                'assessment': None,
            }
            try:
                context.cancellation.check()
                if callable(worker):
                    worker = worker()
                for role in ROLES:
                    context.cancellation.check()
                    parameters = {
                        'apk': str(Path(apk).resolve()),
                        'destination': str(directory / role),
                        'mode': self.mode,
                        'compute_plan': compute_plan,
                        'expected_output_hash': request['candidate' if role == 'candidate' else 'baseline'][
                            'output_hash'
                        ],
                    }
                    if role == 'candidate':
                        node = history.get(variant)
                        parameters['_shader_override'] = {
                            'schemaVersion': 1,
                            'engine_version': capture['engine_version'],
                            'context_id': capture['context_id'],
                            'original_output_hash': request['baseline']['output_hash'],
                            'stage': 'compute',
                            'artifact': node['result']['artifact'],
                            **{k: node['result']['compilation'][k] for k in ('artifact_sha256', 'output_hash')},
                        }
                    context.log(f'Declared {self.mode} compute: ' + role)
                    response = worker.run(context, parameters)
                    if not response.get('ok'):
                        raise ValueError(response.get('error', f'{self.label} device trial failed'))
                assessment = self.assess(directory, request)
                write_json(directory / 'assessment.json', assessment)
                record.update(state=assessment['state'], assessment=assessment)
            except Exception as error:
                record['error'] = str(error)
                write_json(directory / 'error.json', {'error': str(error)})
                raise
            finally:
                record['files'] = {
                    p.relative_to(directory).as_posix(): digest(p) for p in directory.rglob('*') if p.is_file()
                }
                node = history.get(variant)
                history.finish(
                    variant,
                    node['status'],
                    node['reason'],
                    {**node['result'], self.validation_key: [*node['result'].get(self.validation_key, []), record]},
                )
        return {
            'experiment': str(root),
            'variant': variant,
            'passed': assessment['passed'],
            'validation': record,
            'report': unreal.report(root),
        }
