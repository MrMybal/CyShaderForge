#include "common.hlsli"
[shader("miss")] void MissB(inout Result r) { r.hit=20+LocalValue(); r.instance=0; r.primitive=0; r.distance=-1; }
