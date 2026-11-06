#include "common.hlsli"
[shader("closesthit")] void ClosestB(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=uint(2); r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
