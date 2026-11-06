Buffer<uint> Input:register(t0,space1); RWBuffer<uint> Output:register(u0,space1);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=65) return; uint value=Input[id.x]*3+7; Output[id.x]=value; }
// Semantics-preserving identity candidate for contract validation.
