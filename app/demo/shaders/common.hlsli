// The interface is fixed across candidates. Four DWORDs match cbuffer packing.
StructuredBuffer<uint> Input : register(t0);
RWStructuredBuffer<uint> Output : register(u0);
cbuffer Parameters : register(b0) { uint Count; uint Reserved0; uint Reserved1; uint Reserved2; };
