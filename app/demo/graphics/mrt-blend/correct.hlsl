struct O { float4 c0:SV_Target0; float4 c1:SV_Target1; }; O main() { O o; o.c0=float4(.25,.5,.75,1); o.c1=float4(.5,.25,.125,.5); return o; }
// Identity candidate; no speedup claim.
