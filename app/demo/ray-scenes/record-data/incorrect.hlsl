#include "common.hlsli"
[shader("closesthit")] void ClosestB(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=3+LocalValue(); r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
