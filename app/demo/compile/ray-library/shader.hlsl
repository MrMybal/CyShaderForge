RWTexture2D<float4> Output:register(u0);
struct Payload { float3 color; };
[shader("raygeneration")] void RayGeneration() { Output[DispatchRaysIndex().xy]=float4(1,0,0,1); }
[shader("miss")] void Miss(inout Payload payload) { payload.color=float3(0,1,0); }
[shader("closesthit")] void ClosestHit(inout Payload payload,in BuiltInTriangleIntersectionAttributes attr) { payload.color=float3(attr.barycentrics,0); }
[shader("anyhit")] void AnyHit(inout Payload payload,in BuiltInTriangleIntersectionAttributes attr) { if(attr.barycentrics.x<0) IgnoreHit(); }
[shader("intersection")] void Intersection() { BuiltInTriangleIntersectionAttributes attr; attr.barycentrics=float2(0,0); ReportHit(1.0,0,attr); }
[shader("callable")] void Callable(inout Payload payload) { payload.color=float3(0,0,1); }
