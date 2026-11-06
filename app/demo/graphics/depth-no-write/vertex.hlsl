#include "common.hlsli"
VOut main(uint id:SV_VertexID) { float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
VOut o; o.position=float4(positions[id%3],id<3?.25:.75,1); o.uv=float2(id<3?0:1,0); return o; }
