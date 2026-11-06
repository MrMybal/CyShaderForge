#include "common.hlsli"
[shader("callable")] void Callable(inout CallData data) { data.tag=data.tag + (3+4); }
