#include "common.hlsli"
groupshared Payload payload;
[numthreads(16,1,1)] void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID) {
    if(t==0) { payload.rgba=Rgba; payload.base=group.x*4; }
    GroupMemoryBarrierWithGroupSync();
    DispatchMesh(Cull==0?1:0,1,1,payload);
}
