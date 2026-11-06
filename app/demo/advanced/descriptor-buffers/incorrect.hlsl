cbuffer Root:register(b0) { uint Count; uint Which; uint Param; uint Reserved; }
struct Params { uint factor; uint3 pad; }; ConstantBuffer<Params> Parameters[2]:register(b2,space1);
StructuredBuffer<uint> Inputs[3]:register(t0,space1); RWStructuredBuffer<uint> Outputs[2]:register(u0,space1);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=Count) return; Outputs[0][id.x]=Inputs[Which][id.x]*Parameters[Param].factor + 9; Outputs[1][id.x]=Outputs[0][id.x]+1; }
