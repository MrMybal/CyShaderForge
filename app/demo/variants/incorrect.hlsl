#include "common.hlsli"

[numthreads(64, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    if (id.x >= Count) return;
    // Deliberate error, visible even on an all-zero input.
    Output[id.x] = Input[id.x] + 1;
}
