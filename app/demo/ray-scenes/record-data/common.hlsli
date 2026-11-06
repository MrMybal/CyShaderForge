cbuffer Root:register(b0) { uint Count; uint Mask; uint Which; uint Reserved; }
RaytracingAccelerationStructure Scene:register(t0,space1);
struct Ray { float3 origin; float tmin; float3 direction; float tmax; };
struct Result { uint hit; uint instance; uint primitive; float distance; };
struct CallData { uint tag; };
StructuredBuffer<Ray> Rays:register(t1,space1);
RWStructuredBuffer<Result> Output:register(u0);

#ifdef __spirv__
[[vk::shader_record_ext]]
#endif
cbuffer LocalData:register(b31,space7) { uint LocalTag; uint LocalSalt; uint LocalThird; uint LocalFourth; }
uint LocalValue() { return LocalTag+2*LocalSalt+3*LocalThird+5*LocalFourth; }
