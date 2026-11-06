#include "common.hlsli"
struct Primitive { uint id:TEXCOORD1; bool culled:SV_CullPrimitive; };
[outputtopology("triangle")][numthreads(32,1,1)]
void main(uint t:SV_GroupIndex, out vertices VOut vertices[3],out indices uint3 triangles[1],out primitives Primitive prim[1]) {
    SetMeshOutputCounts(3,1);
    float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
    if(t<3) { vertices[t].position=float4(positions[t],0,1); vertices[t].color=float4(0,0,0,0); }
    if(t==0) { triangles[0]=uint3(0,1,2); prim[0].id=7; prim[0].culled=Cull!=0; }
}
