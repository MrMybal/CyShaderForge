#include "common.hlsli"
[shader("closesthit")] void ClosestHit(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=3; r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
