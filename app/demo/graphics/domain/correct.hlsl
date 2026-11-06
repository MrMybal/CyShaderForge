#include "common.hlsli"
[domain("tri")] VOut main(Factors f,float3 bary:SV_DomainLocation,const OutputPatch<VOut,3> points) {
 VOut o; o.position=points[0].position*bary.x+points[1].position*bary.y+points[2].position*bary.z;
 o.uv=points[0].uv*bary.x+points[1].uv*bary.y+points[2].uv*bary.z; return o; }
// Identity candidate: exercise the complete raster validation cycle.
