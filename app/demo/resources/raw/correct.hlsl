ByteAddressBuffer Input:register(t0,space1); RWByteAddressBuffer Output:register(u0,space1);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=65) return; uint value=Input.Load(id.x*4)*3+7; Output.Store(id.x*4,value); }
// Semantics-preserving identity candidate for contract validation.
