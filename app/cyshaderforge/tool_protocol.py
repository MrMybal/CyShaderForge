"""Application protocol and compatibility commands for existing automation clients."""

from copy import deepcopy

from .job_files import export_job, import_file
from .jobs import PRIORITIES, CyToolError, validate_parameters

OBJECT = {'type': 'object'}
STRING = {'type': 'string'}
BOOL = {'type': 'boolean'}
NUMBER = {'type': 'number', 'exclusiveMinimum': 0}
JOB_ID = {'jobId': STRING}
SESSION_ID = {'sessionId': STRING}
OPERATION_ID = {'operationId': STRING}
SELECTORS = {'backendId': STRING, 'modelId': STRING}
SUBMIT_OPTIONS = dict(
    **SELECTORS,
    priority={'enum': list(PRIORITIES)},
    queueTimeout=NUMBER,
    executionTimeout=NUMBER,
)
WRITES = {
    'FinishTask',
    'CloseSession',
    'KeepTaskAlive',
    'ImportFile',
    'ExportJob',
    'CancelJob',
    'ShareJob',
    'ReleaseResources',
}


def schema(properties=None, required=()):
    result = dict(type='object', properties=properties or {}, additionalProperties=False)
    if required:
        result['required'] = list(required)
    return result


# The asynchronous envelopes remain usable by existing clients. Domain schemas come from the registry.
CONTROLS = {
    'describe': ('DescribeTool', schema(), 'Describe the application and all operation schemas.'),
    'status': ('GetRuntimeStatus', schema(), 'Read the job scheduler status.'),
    'list_jobs': ('ListJobs', schema(), 'List jobs visible to the authenticated client.'),
    'get_job': ('GetJob', schema(JOB_ID, JOB_ID), 'Read job progress and terminal outputs by job ID.'),
    'cancel_job': ('CancelJob', schema(JOB_ID, JOB_ID), 'Request cancellation of a job you own.'),
    'events': (
        'GetEvents',
        schema({'after': {'type': 'integer', 'minimum': 0}}),
        'Read visible job events after a sequence number.',
    ),
    'capabilities': ('GetCapabilities', schema(), 'List application protocol capabilities.'),
    'list_operations': ('ListOperations', schema(), 'List all operation descriptors.'),
    'describe_operation': (
        'DescribeOperation',
        schema(OPERATION_ID, OPERATION_ID),
        'Return the exact input and output schemas for one operation.',
    ),
    'list_backends': ('ListBackends', schema(), 'List separately registered protocol backends.'),
    'list_models': ('ListModels', schema({'backendId': STRING}), 'List separately registered protocol models.'),
    'system_resources': ('GetSystemResources', schema(), 'Read available processor, RAM and disk resources.'),
    'estimate': (
        'EstimateResources',
        schema(dict(**OPERATION_ID, parameters=OBJECT, **SELECTORS), OPERATION_ID),
        'Estimate resource use for a job.',
    ),
    'can_run': (
        'CanRun',
        schema(dict(**OPERATION_ID, parameters=OBJECT, **SELECTORS), OPERATION_ID),
        'Check the resources needed for a job.',
    ),
    'diagnose': ('Diagnose', schema(), 'Check application handlers and host resources.'),
    'release_resources': (
        'ReleaseResources',
        schema({'level': STRING}, ('level',)),
        'Release idle application process workers.',
    ),
    'begin_task': (
        'CreateSession',
        schema({'temporary': BOOL, 'retentionSeconds': NUMBER}),
        'Start an additional temporary job task.',
    ),
    'finish_task': (
        'FinishTask',
        schema(dict(**SESSION_ID, cancelRunning=BOOL)),
        'Remove temporary task artifacts once all workers and consumers stop. Export wanted results first.',
    ),
    'keep_task_alive': ('KeepTaskAlive', schema(SESSION_ID), 'Renew a temporary task.'),
    'export_job': (
        'ExportJob',
        schema(dict(**JOB_ID, destination=STRING), ('jobId', 'destination')),
        'Copy a stopped job to a new durable directory.',
    ),
    'import_file': (
        'ImportFile',
        schema(dict(**SESSION_ID, source=STRING, companions={'type': 'array', 'items': STRING}), ('source',)),
        'Stage an absolute local file and optional relative sidecars.',
    ),
}
REQUESTS = {method: spec for method, spec, _ in CONTROLS.values()}
REQUESTS.update(
    {
        'CloseSession': schema(SESSION_ID, SESSION_ID),
        'SubmitJob': schema(
            dict(**SESSION_ID, **OPERATION_ID, parameters=OBJECT, **SUBMIT_OPTIONS),
            ('sessionId', 'operationId', 'parameters'),
        ),
        'ShareJob': schema(
            dict(
                **JOB_ID,
                visibility={'enum': ['Owner', 'Shared', 'Global']},
                sharedWith={'type': 'array', 'items': STRING},
            ),
            JOB_ID,
        ),
    }
)


def invoke_legacy(runtime, principal, method, params):
    if method not in REQUESTS:
        raise CyToolError('UnknownMethod', 'Unknown application method')
    p = validate_parameters(params, REQUESTS[method])
    if method in WRITES | {'ShareJob'} and 'read-only' in principal.permissions:
        raise CyToolError('AccessDenied', 'Writing is not enabled for this caller')
    if method == 'DescribeTool':
        return deepcopy(runtime.descriptor)
    if method == 'ListOperations':
        return deepcopy(runtime.descriptor['operations'])
    if method == 'DescribeOperation':
        return runtime.operation(p['operationId'])
    if method == 'GetCapabilities':
        return runtime.descriptor['capabilities']
    if method in ('ListBackends', 'ListModels'):
        return []
    if method == 'GetSystemResources':
        return runtime.system_resources()
    if method == 'Diagnose':
        return dict(
            system=runtime.system_resources(),
            operations=[
                dict(operationId=name, handlerRegistered=name in runtime.handlers) for name in runtime.operations
            ],
        )
    if method == 'GetRuntimeStatus':
        return runtime.status()
    if method in ('EstimateResources', 'CanRun'):
        runtime.check_operation(principal, runtime.operation(p['operationId']))
        handler = runtime.estimate_resources if method == 'EstimateResources' else runtime.can_run
        return handler(p['operationId'], p.get('parameters', {}), p.get('backendId', ''), p.get('modelId', ''))
    if method == 'CreateSession':
        return runtime.create_session(
            principal, temporary=p.get('temporary', True), retention_seconds=p.get('retentionSeconds', 3600)
        )
    if method in ('FinishTask', 'CloseSession'):
        return runtime.finish_task(principal, p['sessionId'], cancel_running=p.get('cancelRunning', False))
    if method == 'KeepTaskAlive':
        return runtime.keep_task_alive(principal, p['sessionId'])
    if method == 'ImportFile':
        return import_file(runtime, principal, p['sessionId'], p['source'], p.get('companions', ()))
    if method == 'ExportJob':
        return export_job(runtime, principal, p['jobId'], p['destination'])
    if method == 'SubmitJob':
        return runtime.submit(
            principal,
            p['sessionId'],
            p['operationId'],
            p['parameters'],
            backend_id=p.get('backendId', ''),
            model_id=p.get('modelId', ''),
            priority=p.get('priority', 'Normal'),
            queue_timeout=p.get('queueTimeout'),
            execution_timeout=p.get('executionTimeout'),
        )
    if method == 'GetJob':
        return runtime.get_job(principal, p['jobId'])
    if method == 'ListJobs':
        return runtime.list_jobs(principal)
    if method == 'CancelJob':
        return runtime.cancel(principal, p['jobId'])
    if method == 'ShareJob':
        return runtime.share_job(principal, p['jobId'], p.get('visibility', 'Owner'), p.get('sharedWith', []))
    if method == 'GetEvents':
        return runtime.events(principal, p.get('after', 0))
    if method == 'ReleaseResources':
        if 'manageResources' not in principal.permissions:
            raise CyToolError('AccessDenied', 'manageResources permission required')
        if p['level'] not in ('Temporary', 'Job', 'Model', 'Worker', 'All'):
            raise CyToolError('InvalidParameters', 'Unknown release level')
        with runtime.condition:
            if runtime.tokens:
                raise CyToolError('Busy', 'Wait for active jobs before releasing workers')
            for worker in runtime.workers.values():
                worker.release(p['level'])
        return {'released': p['level'], 'resources': runtime.resource_status()}
    raise AssertionError(method)


def dispatch_legacy(runtime, principal, request):
    response = {'protocolVersion': '1.0', 'id': request.get('id') if isinstance(request, dict) else None}
    try:
        request = validate_parameters(
            request,
            schema(
                {
                    'protocolVersion': {'const': '1.0'},
                    'id': {},
                    'method': STRING,
                    'params': OBJECT,
                },
                ('protocolVersion', 'id', 'method', 'params'),
            ),
        )
        response['result'] = invoke_legacy(runtime, principal, request['method'], request['params'])
    except CyToolError as error:
        response['error'] = error.to_dict()
    except (KeyError, OSError, TypeError, ValueError) as error:
        response['error'] = CyToolError('InvalidParameters', str(error)).to_dict()
    return response
