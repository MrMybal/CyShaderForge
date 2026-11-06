#include "common.hlsli"
[shader("miss")] void MissA(inout Result r) { r.hit=10+LocalValue(); r.instance=0; r.primitive=0; r.distance=-1; }
