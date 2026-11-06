cbuffer Root:register(b0) { uint Count; uint3 Reserved; }
StructuredBuffer<uint> Input:register(t0); RWStructuredBuffer<uint> Output:register(u1);
RWTexture2D<uint> Scratch:register(u0);
[numthreads(16,1,1)] void finish(uint3 id:SV_DispatchThreadID) { if(id.x<Count) Output[id.x]=Scratch[uint2(id.x,0)]*2+Input[Count-1-id.x]; }
