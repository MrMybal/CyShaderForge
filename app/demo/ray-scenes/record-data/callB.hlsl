#include "common.hlsli"
[shader("callable")] void CallB(inout CallData data) { data.tag=11+LocalValue(); }
