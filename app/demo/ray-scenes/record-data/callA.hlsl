#include "common.hlsli"
[shader("callable")] void CallA(inout CallData data) { data.tag=7+LocalValue(); }
