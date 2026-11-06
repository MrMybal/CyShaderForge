cbuffer Root:register(b0) { uint Count; uint Which; uint Param; uint Reserved; }
Texture2D<float> Inputs[3]:register(t0,space1); SamplerState States[2]:register(s0,space1); RWStructuredBuffer<float> Outputs[2]:register(u0,space1);
[numthreads(64,1,1)] void main(uint3 id:SV_DispatchThreadID) { if(id.x>=Count) return; Outputs[0][id.x]=Inputs[Which].SampleLevel(States[Param],float2((id.x+.5)/257.,.5),0) + 7; Outputs[1][id.x]=Outputs[0][id.x]+1; }
