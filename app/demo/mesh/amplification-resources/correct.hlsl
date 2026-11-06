#include "common.hlsli"
StructuredBuffer<uint> Control:register(t1,space1);
RWStructuredBuffer<uint> Counter:register(u2,space1);
groupshared Payload payload;
[numthreads(16,1,1)] void main(uint t:SV_GroupIndex,uint3 group:SV_GroupID) {
    if(t==0) { payload.rgba=Rgba; payload.base=group.x*4; Counter[0]+=7; }
    GroupMemoryBarrierWithGroupSync();
    DispatchMesh(Control[0],1,1,payload);
}
