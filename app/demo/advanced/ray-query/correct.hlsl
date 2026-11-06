cbuffer Root:register(b0) { uint Count; uint Mask; uint2 Reserved; }
RaytracingAccelerationStructure Scene:register(t0,space1);
struct Ray { float3 origin; float tmin; float3 direction; float tmax; };
struct Result { uint hit; uint instance; uint primitive; float distance; };
StructuredBuffer<Ray> Rays:register(t1,space1); RWStructuredBuffer<Result> Output:register(u0);
[numthreads(32,1,1)] void main(uint3 id:SV_DispatchThreadID) {
 if(id.x>=Count) return; Ray input=Rays[id.x]; RayDesc ray;
 ray.Origin=input.origin; ray.Direction=input.direction; ray.TMin=input.tmin; ray.TMax=input.tmax;
 RayQuery<RAY_FLAG_FORCE_OPAQUE> query; query.TraceRayInline(Scene,RAY_FLAG_NONE,Mask,ray);
 while(query.Proceed()) {}
 Result r; r.hit=0; r.instance=0; r.primitive=0; r.distance=-1;
 if(query.CommittedStatus()==COMMITTED_TRIANGLE_HIT) { r.hit=1; r.instance=query.CommittedInstanceID(); r.primitive=query.CommittedPrimitiveIndex(); r.distance=query.CommittedRayT(); }
 Output[id.x]=r;
}
