Texture2D<float4> Input:register(t0); SamplerState Linear:register(s0); RWStructuredBuffer<float4> Output:register(u0);
[numthreads(8,8,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=16||id.y>=8) return; Output[id.y*16+id.x]=Input.SampleLevel(Linear,(float2(id.xy)+.5)/float2(16,8),0)*2+1; }
// Semantics-preserving identity candidate for contract validation.
