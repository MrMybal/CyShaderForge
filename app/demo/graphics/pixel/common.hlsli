struct VOut { float4 position:SV_Position; float2 uv:TEXCOORD0; };
struct Factors { float edges[3]:SV_TessFactor; float inside:SV_InsideTessFactor; };
