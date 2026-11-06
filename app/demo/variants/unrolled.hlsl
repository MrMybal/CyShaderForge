#include "common.hlsli"

[numthreads(64, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    if (id.x >= Count) return;
    uint sum = 0;
    [unroll]
    for (uint k = 0; k < 32; ++k)
        sum += Input[(id.x + k) % Count];
    Output[id.x] = sum;
}
