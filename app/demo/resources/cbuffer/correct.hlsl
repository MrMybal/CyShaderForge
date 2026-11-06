RWStructuredBuffer<uint> Output:register(u0);
cbuffer Params:register(b2,space1) { uint Count; uint Factor; uint Bias; uint Reserved; }
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<Count) Output[id.x]=id.x*Factor+Bias; }
// Semantics-preserving identity candidate for contract validation.
