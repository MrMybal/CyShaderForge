#include "common.hlsli"
[shader("raygeneration")] void RayGeneration() {
 uint3 index=DispatchRaysIndex(), dimensions=DispatchRaysDimensions();
 uint i=index.x+dimensions.x*(index.y+dimensions.y*index.z); if(i>=Count) return;
 Ray input=Rays[i]; RayDesc ray; ray.Origin=input.origin; ray.Direction=input.direction;
 ray.TMin=input.tmin; ray.TMax=input.tmax;
 Result r; r.hit=0; r.instance=0; r.primitive=0; r.distance=-1;
 uint rayType=Which&1; TraceRay(Scene,RAY_FLAG_NONE,Mask,rayType,0,rayType,ray,r);
 CallData data; data.tag=0; CallShader(rayType,data); r.hit+=data.tag; r.hit+=LocalValue();
 Output[i]=r;
}
