struct Record { float2 position; uint id; float weight; };
StructuredBuffer<Record> Input:register(t0); RWStructuredBuffer<Record> Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=65) return; Record r=Input[id.x]; r.position=r.position*2+float2(1,-1); r.id^=123; r.weight+=1; Output[id.x]=r; }
// Semantics-preserving identity candidate for contract validation.
