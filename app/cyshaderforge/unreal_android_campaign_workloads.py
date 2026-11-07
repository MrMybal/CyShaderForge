"""Validation adapters for prepared Android campaigns, independent of their ledger."""

from . import (
    unreal_android_material as material,
    unreal_android_validation as compute,
    unreal_android_buffer as buffer,
    unreal_android_texture as texture,
)
from .project import confined
import json


class MaterialScene:
    apk_fields = ('apk',)
    validation_key = 'android_scene_validations'
    readback_phases = 2

    @staticmethod
    def case_count(request):
        return len(request.get('scene_plan', {}).get('cases', [0, 1, 2]))

    @staticmethod
    def trials(row):
        return [(role, 'apk') for role in material.ROLES]

    @staticmethod
    def prepare(history, capture, row, identities):
        return material.prepare_request(
            history,
            capture,
            row['variant'],
            row['probe_variant'],
            identities['apk']['apk_sha256'],
            row['map'],
            row['material'],
            xr=row.get('xr', False),
            channel_tolerance=row.get('channel_tolerance', 1),
            probe_min_pixels=row.get('probe_min_pixels', 16),
            scene_plan=row.get('scene_plan'),
        )

    @staticmethod
    def check_record(root, row, data, record):
        saved = json.loads((confined(root, record['directory']) / 'request.json').read_text(encoding='utf8'))
        if saved != row['request']:
            raise ValueError('Campaign verdict differs from its frozen APK, variants, map, XR or comparison plan')

    @staticmethod
    def configuration(row, record):
        request = row['request']
        return {
            'hardware': record['assessment']['hardware'],
            'apk': row['apk_identity'],
            **{k: request[k] for k in ('map', 'xr', 'channel_tolerance', 'probe_min_pixels')},
            'scene_plan': request.get('scene_plan'),
            'rendering_configuration': record['assessment'].get('rendering_configuration'),
        }

    @staticmethod
    def run(context, root, row, worker):
        request = row['request']
        return material.validate(
            context,
            confined(root, row['experiment']),
            row['variant'],
            row['probe_variant'],
            confined(root, row['apk']),
            row['map'],
            row['material'],
            worker,
            xr=request['xr'],
            channel_tolerance=request['channel_tolerance'],
            probe_min_pixels=request['probe_min_pixels'],
            scene_plan=request.get('scene_plan'),
        )


class GlobalCompute:
    apk_fields = ('baseline_apk', 'candidate_apk')
    validation_key = 'android_validations'
    readback_phases = 1

    @staticmethod
    def case_count(request):
        return len(request['counts'])

    @staticmethod
    def trials(row):
        return [('baseline', 'baseline_apk'), ('candidate', 'candidate_apk')]

    @staticmethod
    def prepare(history, capture, row, identities):
        return compute.prepare_request(history, capture, row['variant'], identities)

    @staticmethod
    def check_record(root, row, data, record):
        request = row['request']
        baseline = next(n for n in data['variants'] if n['id'] == request['baseline']['variant'])
        references = [
            r
            for r in baseline['result'].get('android_validations', [])
            if r['id'] == record.get('reference_validation_id')
        ]
        if len(references) != 1 or references[0]['state'] != 'passed':
            raise ValueError('Compute campaign requires an exact passing original reference')
        for role, proof in (('baseline', references[0]), ('candidate', record)):
            if proof['receipt']['output_hash'].lower() != request[role]['output_hash'].lower():
                raise ValueError('Compute campaign native shader differs from its frozen compilation')
            if any(proof['receipt']['apk'].get(k) != v for k, v in request['apks'][role + '_apk'].items()):
                raise ValueError('Compute campaign evidence differs from its frozen APK pair')
        if record.get('request_sha256'):
            saved = json.loads((confined(root, record['directory']) / 'request.json').read_text(encoding='utf8'))
            if saved != {'role': 'candidate', 'request': request}:
                raise ValueError('Compute campaign request differs from its evidence')
        # The experiment verifier independently checks both raw oracle/guard outputs,
        # the linked original record and the matching physical hardware/harness.

    @staticmethod
    def configuration(row, record):
        receipt = record['receipt']
        request = row['request']
        return {
            'hardware': {k: receipt[k] for k in ('gpu', 'driver_version', 'android', 'backend', 'engine_version')},
            'apks': row['apk_identities'],
            'oracle': request['oracle'],
            'counts': request['counts'],
            'guard_elements': request['guard_elements'],
        }

    @staticmethod
    def run(context, root, row, worker):
        return compute.validate(
            context,
            confined(root, row['experiment']),
            row['variant'],
            confined(root, row['baseline_apk']),
            confined(root, row['candidate_apk']),
            worker,
        )


class BufferCompute:
    profile = buffer
    apk_fields = ('apk',)
    validation_key = 'android_buffer_validations'
    readback_phases = 1

    @staticmethod
    def case_count(request):
        return len(request['compute_plan']['cases'])

    @staticmethod
    def trials(row):
        return [(role, 'apk') for role in buffer.ROLES]

    @classmethod
    def prepare(cls, history, capture, row, identities):
        return cls.profile.prepare_request(history, capture, row['variant'], identities['apk'], row['compute_plan'])

    @staticmethod
    def check_record(root, row, data, record):
        saved = json.loads((confined(root, record['directory']) / 'request.json').read_text(encoding='utf8'))
        if saved != row['request']:
            raise ValueError('Declared compute campaign differs from its frozen inputs or compiled identities')

    @classmethod
    def configuration(cls, row, record):
        return {
            'hardware': record['assessment']['hardware'],
            'apk': row['apk_identities']['apk'],
            'oracle': cls.profile.PROFILE.oracle,
            'compute_plan': row['request']['compute_plan'],
            'scene_context': record['assessment']['scene_context'],
        }

    @classmethod
    def run(cls, context, root, row, worker):
        return cls.profile.validate(
            context,
            confined(root, row['experiment']),
            row['variant'],
            confined(root, row['apk']),
            row['compute_plan'],
            worker,
        )


class TextureCompute(BufferCompute):
    profile = texture
    validation_key = 'android_texture_validations'


WORKLOADS = {
    'material_scene': MaterialScene(),
    'global_compute': GlobalCompute(),
    'buffer_compute': BufferCompute(),
    'texture_compute': TextureCompute(),
}


def kind(row):
    return row.get('kind', 'material_scene')


def workload(row):
    try:
        return WORKLOADS[kind(row)]
    except KeyError:
        raise ValueError('Unsupported Android campaign workload') from None
