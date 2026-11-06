struct VOut { float4 position:SV_Position; float4 color:COLOR0; };
struct Payload { uint4 rgba; uint base; };
cbuffer Constants:register(b0) { uint4 Rgba; uint Cull; uint3 Padding; };
#ifdef __spirv__
#define PER_PRIMITIVE [[vk::ext_decorate(5271)]]
#define MESH_FRAGMENT [[vk::ext_extension("SPV_EXT_mesh_shader")]] [[vk::ext_capability(5283)]]
#else
#define PER_PRIMITIVE
#define MESH_FRAGMENT
#endif
