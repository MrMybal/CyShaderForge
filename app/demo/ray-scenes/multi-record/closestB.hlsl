#include "common.hlsli"
[shader("closesthit")] void ClosestB(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 r.hit=2; r.instance=InstanceID(); r.primitive=PrimitiveIndex(); r.distance=RayTCurrent();
}
