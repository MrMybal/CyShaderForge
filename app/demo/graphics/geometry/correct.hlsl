#include "common.hlsli"
[maxvertexcount(3)] void main(triangle VOut input[3],inout TriangleStream<VOut> stream) {
 for(uint i=0;i<3;i++) { stream.Append(input[i]); } }
// Identity candidate: exercise the complete raster validation cycle.
