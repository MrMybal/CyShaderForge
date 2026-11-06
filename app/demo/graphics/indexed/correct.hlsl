#include "common.hlsli"
VOut main(float2 position:POSITION) { VOut o; o.position=float4(position,0,1); o.uv=0; return o; }
// Identity candidate: exercise the complete raster validation cycle.
