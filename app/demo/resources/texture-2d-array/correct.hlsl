Texture2DArray<float4> Input:register(t0); RWTexture2DArray<float4> Output:register(u0);
[numthreads(4,4,1)] void main(uint3 id:SV_DispatchThreadID) { if(any(id>=uint3(5,3,2))) return; Output[id]=Input.Load(int4(id,0))*2+1; }
// Semantics-preserving identity candidate for contract validation.
