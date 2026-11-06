#include "common.hlsli"
groupshared Payload payload;
[numthreads(32,1,1)] void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID) {
    if(t==0) { payload.rgba=uint4(0,0,0,0); payload.base=group.x*4; }
    GroupMemoryBarrierWithGroupSync();
    DispatchMesh(Cull==0?1:0,1,1,payload);
}
