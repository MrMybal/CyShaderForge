#include "common.hlsli"
Texture2D<float4> Image:register(t1,space1); SamplerState Point:register(s2,space1);
float4 main(VOut input):SV_Target0 { return Image.SampleLevel(Point,input.uv,0); }
// Identity candidate: exercise the complete raster validation cycle.
