cbuffer Root:register(b0) { uint Count; uint3 Reserved; }
StructuredBuffer<uint> Input:register(t0); RWStructuredBuffer<uint> Output:register(u1);
RWStructuredBuffer<uint> Scratch:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<Count) Scratch[id.x]+=Input[id.x]*3 + 9; }
