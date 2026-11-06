#include "common.hlsli"
float4 main(VOut input):SV_Target0 { return input.uv.x<.5?float4(1,0,0,1):float4(0,1,0,1); }
// Identity candidate; no speedup claim.
