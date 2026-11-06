#include "common.hlsli"
VOut main(uint id:SV_VertexID) { float2 positions[3]={float2(-1,-1),float2(-1,3),float2(3,-1)};
VOut o; o.position=float4(positions[id],0,1); o.uv=positions[id]*float2(.5,-.5)+.5; return o; }
// Identity candidate: exercise the complete raster validation cycle.
