#include "common.hlsli"
[shader("anyhit")] void AnyHit(inout Result r, in BuiltInTriangleIntersectionAttributes attributes) {
 if(PrimitiveIndex()==1) IgnoreHit();
}
