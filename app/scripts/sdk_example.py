"""Drive the same agent loop without a built-in provider or UI."""

import argparse
from pathlib import Path
import time
from cyshaderforge.tool import create_runtime
from cyshaderforge.project import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--adapter', type=int, default=0)
    parser.add_argument('--backend', choices=['d3d12', 'vulkan'], default='d3d12')
    args = parser.parse_args()
    with create_runtime(ROOT / 'data/sdk-example') as runtime:
        actor = runtime.authenticate(runtime.create_client('SDK example')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']

        def invoke(op, parameters):
            job = runtime.submit(actor, session, op, parameters)
            while job['state'] not in ('Completed', 'Failed', 'Cancelled'):
                time.sleep(0.1)
                job = runtime.get_job(actor, job['jobId'])
            if job['state'] != 'Completed':
                raise RuntimeError(job.get('error'))
            return job['outputs']

        file = 'project.vulkan.cysf.json' if args.backend == 'vulkan' else 'project.cysf.json'
        original = invoke('run', {'project': str(ROOT / 'app/demo' / file), 'adapter': args.adapter})
        context = invoke('prepare', {'experiment': original['experiment'], 'strategy': 'loop_unroll'})
        # In production the calling agent supplies its proposal from context['prompt'].
        # This example uses the fixture so no inference service or API key is required.
        result = invoke(
            'propose',
            {
                'experiment': original['experiment'],
                'parent': context['parent'],
                'code': (ROOT / 'app/demo/variants/unrolled.hlsl').read_text(),
                'adapter': args.adapter,
                'provider': 'SDK fixture',
                'model': 'none',
                'changes': 'loop -> unroll',
            },
        )
        print(result['variant'])
        print(result['report']['variants'][-1]['status'])


if __name__ == '__main__':
    main()
