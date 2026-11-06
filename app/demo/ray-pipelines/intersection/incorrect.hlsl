#include "common.hlsli"
StructuredBuffer<float4> Spheres:register(t2,space1);
[shader("intersection")] void Intersection() {
 float4 sphere=Spheres[PrimitiveIndex()]; float3 o=ObjectRayOrigin()-sphere.xyz, d=ObjectRayDirection();
 float a=dot(d,d), b=dot(o,d), c=dot(o,o)-sphere.w*sphere.w, delta=b*b-a*c;
 if(delta<0) return; float root=sqrt(delta); float t=(-b-root)/a;
 if(t<RayTMin()) t=(-b+root)/a;
 if(t>=RayTMin() && t<=RayTCurrent()) { BuiltInTriangleIntersectionAttributes attr; attr.barycentrics=float2(0,0); ReportHit(t+0.25,1,attr); }
}
