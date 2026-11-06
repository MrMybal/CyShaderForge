#include "common.hlsli"
[shader("closesthit")] void ClosestA(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=1+LocalValue(); r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
