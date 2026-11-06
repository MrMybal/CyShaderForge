Texture2D<float4> Input:register(t0); RWTexture2D<float4> Output:register(u0);
[numthreads(4,4,1)] void main(uint3 id:SV_DispatchThreadID) { if(any(id>=uint3(15,7,1))) return; Output[id.xy]=Input.Load(int3(id.xy,0))*2+1; }
// Semantics-preserving identity candidate for contract validation.
