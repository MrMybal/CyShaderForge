"""Compilation fixtures for stages which need a dedicated replay harness."""

from cyshaderforge.project import ROOT, write_json

SHADERS = {
    'mesh': (
        'ms_6_5',
        '''struct Vertex { float4 position:SV_Position; };
[outputtopology("triangle")][numthreads(1,1,1)]
void main(out vertices Vertex output[3],out indices uint3 triangles[1]) {
 SetMeshOutputCounts(3,1); output[0].position=float4(-1,-1,0,1); output[1].position=float4(-1,3,0,1); output[2].position=float4(3,-1,0,1); triangles[0]=uint3(0,1,2); }''',
    ),
    'amplification': (
        'as_6_5',
        '''struct Payload { uint value; }; groupshared Payload payload;
[numthreads(1,1,1)] void main() { payload.value=1; DispatchMesh(1,1,1,payload); }''',
    ),
    'ray-library': (
        'lib_6_3',
        '''RWTexture2D<float4> Output:register(u0);
struct Payload { float3 color; };
[shader("raygeneration")] void RayGeneration() { Output[DispatchRaysIndex().xy]=float4(1,0,0,1); }
[shader("miss")] void Miss(inout Payload payload) { payload.color=float3(0,1,0); }
[shader("closesthit")] void ClosestHit(inout Payload payload,in BuiltInTriangleIntersectionAttributes attr) { payload.color=float3(attr.barycentrics,0); }
[shader("anyhit")] void AnyHit(inout Payload payload,in BuiltInTriangleIntersectionAttributes attr) { if(attr.barycentrics.x<0) IgnoreHit(); }
[shader("intersection")] void Intersection() { BuiltInTriangleIntersectionAttributes attr; attr.barycentrics=float2(0,0); ReportHit(1.0,0,attr); }
[shader("callable")] void Callable(inout Payload payload) { payload.color=float3(0,0,1); }''',
    ),
}


def write_demo():
    root = ROOT / 'app/demo/compile'
    for name, (profile, source) in SHADERS.items():
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'shader.hlsl').write_text(source + '\n', encoding='utf8')
        for backend in ('d3d12', 'vulkan'):
            write_json(
                directory / f'project.{backend}.cysf.json',
                {
                    'schemaVersion': 2,
                    'purpose': 'compile',
                    'name': name + ' compilation only',
                    'backend': backend,
                    'source': {'file': 'shader.hlsl', 'entry': 'main', 'profile': profile, 'options': ['-O3']},
                    'resources': [],
                    'tests': [],
                    'constraints': {
                        'allow_precision_change': False,
                        'allow_approximation': False,
                        'allow_thread_group_change': False,
                    },
                    'comparison': {'absolute': 0, 'relative': 0, 'nonfinite': 'reject'},
                    'benchmark': {
                        'cases': [],
                        'warmup': 2,
                        'repetitions': 7,
                        'rounds': 2,
                        'max_cv': 0.2,
                        'min_gain': 0.03,
                    },
                },
            )
    print(root)


if __name__ == '__main__':
    write_demo()
