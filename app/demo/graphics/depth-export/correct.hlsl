struct O { float4 c:SV_Target0; float d:SV_Depth; }; O main() { O o; o.c=float4(.25,.5,.75,1); o.d=.375; return o; }
// Identity candidate; no speedup claim.
