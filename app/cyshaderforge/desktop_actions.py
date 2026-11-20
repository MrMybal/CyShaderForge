"""Typed operations for the live CyShaderForge window."""

from concurrent.futures import Future, TimeoutError
from queue import Empty, Full, Queue
import threading

from .jobs import CyToolError, validate_parameters
from .strategies import STRATEGIES


VIEWS = {
    'project': 'Project',
    'variants': 'Variants',
    'agent': 'Agent / MCP',
    'options': 'Options',
    'coverage': 'Coverage',
    'unreal': 'Unreal',
    'memory': 'Mémoire',
    'unreal_jobs': 'Lots Unreal',
    'scene_suite': 'Scènes en lot',
    'quest': 'Quest / XR',
    'quest_campaign': 'Campagnes Quest',
    'functions': 'Fonctions HLSL',
    'assistant': 'Assistant',
}
DOCUMENTS = {
    'project': ('project_file', 'project'),
    'experiment': ('experiment', 'variants'),
    'unreal_experiment': ('unreal_experiment', 'unreal'),
    'unreal_batch': ('unreal_batch', 'unreal_jobs'),
    'scene_suite': ('unreal_suite', 'scene_suite'),
    'quest_proof': ('quest_proof', 'quest'),
    'quest_campaign': ('quest_campaign', 'quest_campaign'),
}
TEXT = {'type': 'string'}
INDEX = {'type': 'integer', 'minimum': 0}
FLAG = {'type': 'boolean'}
OBJECT = {'type': 'object'}
FILE_FIELDS = {
    'config_file',
    'export',
    'transformation_file',
    'unreal_capture',
    'unreal_engine',
    'unreal_host',
    'unreal_export',
    'unreal_material_index',
    'unreal_material_inputs_file',
    'unreal_texture_inputs_file',
    'unreal_scene',
    'unreal_scene_plan',
    'unreal_batch_export',
    'unreal_suite_plan',
    'unreal_suite_destination',
    'unreal_suite_export',
    'quest_apk',
    'quest_destination',
    'quest_package_destination',
    'quest_baseline_apk',
    'quest_candidate_apk',
    'quest_scene_plan',
    'quest_compute_plan',
    'quest_campaign_plan',
    'quest_campaign_destination',
    'quest_campaign_export',
    'memory_export',
}
FIELDS = {
    **dict.fromkeys(FILE_FIELDS, TEXT),
    **dict.fromkeys(
        (
            'conditions',
            'android_device',
            'functions_query',
            'memory_query',
            'proposal',
            'provider',
            'model',
            'changes',
            'unreal_code',
            'unreal_filter',
            'unreal_shader_type',
            'unreal_material',
            'unreal_vf',
            'unreal_shader_format',
            'unreal_input_id',
            'unreal_jobs_query',
            'unreal_scene_probe',
            'quest_expected_hash',
            'quest_map',
            'quest_material',
            'quest_probe',
        ),
        TEXT,
    ),
    **dict.fromkeys(('adapter', 'unreal_adapter', 'unreal_permutation'), INDEX),
    **dict.fromkeys(('autosave', 'unreal_batch_retry', 'unreal_suite_retry', 'quest_xr', 'quest_campaign_retry'), FLAG),
    'execution_target': {'enum': ['desktop', 'android']},
    'unreal_backend': {'enum': ['d3d12', 'vulkan']},
    'unreal_feature_level': {'enum': ['sm5', 'sm6']},
    'quest_mode': {'type': 'integer', 'minimum': 0, 'maximum': 3},
    'unreal_batch_max': {'type': 'integer', 'minimum': 1, 'maximum': 64},
    'unreal_suite_max': {'type': 'integer', 'minimum': 1, 'maximum': 64},
    'quest_campaign_max': {'type': 'integer', 'minimum': 1, 'maximum': 16},
    'strategy': {'enum': list(STRATEGIES)},
    'quest_campaign_rows': {'type': 'array', 'maxItems': 16, 'items': OBJECT},
    'unreal_selections': {'type': 'array', 'maxItems': 128, 'items': OBJECT},
    'unreal_job_ids': {'type': 'array', 'maxItems': 64, 'items': TEXT},
}
CHOICE_FIELDS = {
    'execution_target': ('desktop', 'android'),
    'unreal_backend': ('d3d12', 'vulkan'),
    'unreal_feature_level': ('sm5', 'sm6'),
}
THEMES = ('mid-grey', 'light-grey', 'amber-night', 'violet', 'navy')
CONTENTS = {
    'project': 'project',
    'source': 'code',
    'experiment': 'report',
    'unreal_experiment': 'unreal_report',
    'functions': 'functions_query_result',
    'function_scan': 'functions_report',
    'memory': 'memory_result',
    'unreal_jobs': 'unreal_jobs_result',
    'unreal_batch': 'unreal_batch_result',
    'scene_suite': 'unreal_suite_result',
    'quest_proof': 'quest_result',
    'quest_campaign': 'quest_campaign_result',
    'quest_preview': 'quest_campaign_preview',
    'coverage': 'capabilities',
    'compilation': 'compilation',
    'prepared_context': 'prompt',
    'unreal_context': 'unreal_prompt',
    'logs': 'log',
}


def descriptors():
    """Build the shared catalogue entries for actions on the GUI thread."""
    definitions = {
        'desktop_state': (
            {},
            (),
            'Read the current view, document paths, preferences, selections, and available controls.',
        ),
        'desktop_read': (
            {'section': {'enum': list(CONTENTS)}},
            ('section',),
            'Read a specific panel, including an unsaved project or HLSL draft, a report, proof, or logs.',
        ),
        'desktop_focus': ({'view': {'enum': list(VIEWS)}}, ('view',), 'Switch the visible CyShaderForge tab.'),
        'desktop_open': (
            {'document': {'enum': list(DOCUMENTS)}, 'path': TEXT, 'focus': FLAG},
            ('document', 'path'),
            'Open and validate a project, an experiment, an Unreal batch or scene suite, or a Quest proof or campaign.',
        ),
        'desktop_new_demo': (
            {'destination': TEXT},
            ('destination',),
            'Create and open a copy of the demo project in a new folder.',
        ),
        'desktop_update': (
            {'fields': {'type': 'object', 'properties': FIELDS, 'additionalProperties': False}},
            ('fields',),
            'Set the typed controls for the open desktop workflows, including execution and Unreal targets.',
        ),
        'desktop_select': (
            {'experiment': TEXT, 'unreal_experiment': TEXT, 'test_case': TEXT, 'memory': INDEX},
            (),
            'Select variants by ID, a project test case by ID, or a transformation memory result by index.',
        ),
        'desktop_project_draft': (
            {'project': OBJECT, 'source': TEXT, 'revision': TEXT},
            ('revision',),
            'Replace the unsaved project JSON or shader text using the revision from desktop_state.',
        ),
        'desktop_save_project': (
            {'revision': TEXT},
            ('revision',),
            'Validate and persist the current project and HLSL draft.',
        ),
        'desktop_preferences': (
            {
                'language': {'enum': ['en', 'fr']},
                'theme': {'enum': list(THEMES)},
                'font': {'type': 'number', 'minimum': 13, 'maximum': 24},
                'save': FLAG,
            },
            (),
            'Apply the language, theme, or font size and optionally save the preferences.',
        ),
        'desktop_configuration': (
            {'action': {'enum': ['load', 'save']}, 'path': TEXT},
            ('action', 'path'),
            'Load or save the same desktop generation configuration used in Options.',
        ),
        'desktop_refresh': (
            {
                'panel': {
                    'enum': [
                        'project',
                        'experiment',
                        'unreal_experiment',
                        'unreal_batch',
                        'scene_suite',
                        'quest_proof',
                        'quest_campaign',
                        'memory',
                    ]
                }
            },
            ('panel',),
            'Reload the current document or refresh the transformation memory panel.',
        ),
        'desktop_present_job': (
            {'job_id': TEXT},
            ('job_id',),
            'Display the result of a business operation in the desktop window.',
        ),
        'desktop_list_jobs': (
            {},
            (),
            'List recent app jobs and their IDs for use with desktop_present_job or desktop_cancel_job.',
        ),
        'desktop_run': (
            {'operation': TEXT, 'arguments': OBJECT},
            ('operation',),
            'Start a business operation from the window using current document and target defaults. Show the job in the window.',
        ),
        'desktop_cancel_job': (
            {'job_id': TEXT},
            (),
            'Stop the selected or named app job with the normal cancellation rules.',
        ),
    }
    for name, (properties, required, description) in definitions.items():
        yield {
            'id': name,
            'name': name,
            'description': description + ' Requires a connected CyShaderForge window.',
            'inputSchema': {
                'type': 'object',
                'properties': properties,
                'required': list(required),
                'additionalProperties': False,
            },
            'outputSchema': OBJECT,
            'resourceRequirements': {},
            'supportedBackends': [],
            'permissions': [],
            'canRunAsync': True,
            'canCancel': True,
            'supportsProgress': False,
            'exclusiveGroups': [],
            'execution': 'desktop',
        }


class DesktopActions:
    """Send calls to the UI thread. Cancel work that has not yet been applied."""

    def __init__(self, principal, handlers):
        self.principal = principal
        self.handlers = handlers
        self.requests = Queue(maxsize=32)
        self.lock = threading.Lock()
        self.closed = False

    def invoke(self, operation, args, principal, check):
        if principal.client_id != self.principal.client_id:
            raise CyToolError('AccessDenied', 'Live desktop controls belong to the window owner')
        check()
        data = validate_parameters(args, operation['inputSchema'])
        result = Future()
        with self.lock:
            if self.closed:
                raise CyToolError('DesktopRequired', 'The CyShaderForge window has closed')
            try:
                self.requests.put_nowait((self.handlers[operation['id']], data, principal, result))
            except Full as error:
                raise CyToolError('Busy', 'The desktop has too many queued actions') from error
        while True:
            try:
                return result.result(timeout=0.05)
            except TimeoutError:
                if result.done():
                    return result.result()
                try:
                    check()
                except CyToolError:
                    if result.cancel():
                        raise
                    return result.result()

    def poll(self):
        for _ in range(8):
            try:
                handler, args, principal, result = self.requests.get_nowait()
            except Empty:
                return
            if result.set_running_or_notify_cancel():
                try:
                    result.set_result(handler(args, principal))
                except Exception as error:
                    result.set_exception(error)

    def close(self):
        with self.lock:
            self.closed = True
            while not self.requests.empty():
                _, _, _, result = self.requests.get_nowait()
                if result.set_running_or_notify_cancel():
                    result.set_exception(CyToolError('DesktopRequired', 'The CyShaderForge window has closed'))
