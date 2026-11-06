#include "common.hlsli"
[outputtopology("triangle")][numthreads(32,1,1)]
void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID, out vertices VOut vertices[4],out indices uint3 triangles[2]) {
    uint tile=group.x+2*group.y+4*group.z;
    float2 start=float2(-1.0+float(tile%4)*.5,-1.0+float(tile/4));
    float2 corners[4]={float2(0,0),float2(0,1),float2(.5,0),float2(.5,1)};
    SetMeshOutputCounts(4,2);
    if(t<4) { vertices[t].position=float4(start+corners[t],0,1); vertices[t].color=float4(0,0,0,0)+float4(tile*.125,0,0,0); }
    if(t==0) { triangles[0]=uint3(0,1,2); triangles[1]=uint3(2,1,3); }
}
