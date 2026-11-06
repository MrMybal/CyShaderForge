StructuredBuffer<vector<float16_t,2> > Input:register(t0); RWStructuredBuffer<vector<float16_t,2> > Output:register(u0);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x<65) Output[id.x]=Input[id.x]*2+1; }
// Semantics-preserving identity candidate for contract validation.
