#include "common.hlsli"
[shader("miss")] void Miss(inout Result r) { r.hit=4; r.instance=0; r.primitive=0; r.distance=-1; }
