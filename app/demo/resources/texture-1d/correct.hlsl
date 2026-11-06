Texture1D<float4> Input:register(t0); RWTexture1D<float4> Output:register(u0);
[numthreads(4,4,1)] void main(uint3 id:SV_DispatchThreadID) { if(any(id>=uint3(9,1,1))) return; Output[id.x]=Input.Load(int2(id.x,0))*2+1; }
// Semantics-preserving identity candidate for contract validation.
