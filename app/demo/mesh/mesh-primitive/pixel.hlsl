#include "common.hlsli"
MESH_FRAGMENT float4 main(VOut input, PER_PRIMITIVE nointerpolation uint primitive:TEXCOORD1):SV_Target0 { return input.color+float4(primitive*.125,0,0,0); }
