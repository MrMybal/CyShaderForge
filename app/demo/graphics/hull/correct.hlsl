#include "common.hlsli"
Factors patch(InputPatch<VOut,3> points) { Factors f; f.edges[0]=1; f.edges[1]=1; f.edges[2]=1; f.inside=1; return f; }
[domain("tri")][partitioning("integer")][outputtopology("triangle_cw")][outputcontrolpoints(3)][patchconstantfunc("patch")]
VOut main(InputPatch<VOut,3> points,uint id:SV_OutputControlPointID) { return points[id]; }
// Identity candidate: exercise the complete raster validation cycle.
