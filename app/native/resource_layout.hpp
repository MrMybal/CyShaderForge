#pragma once
#include <json.hpp>
#include <string>
#include <cstdint>
// Shared names describe packed host bytes; API row/placement alignment stays in each backend.
#define CYSF_FORMATS(X) \
 X(r32_float,R32_FLOAT,R32_SFLOAT,float32,1,4) X(rg32_float,R32G32_FLOAT,R32G32_SFLOAT,float32,2,8) X(rgba32_float,R32G32B32A32_FLOAT,R32G32B32A32_SFLOAT,float32,4,16) \
 X(r32_uint,R32_UINT,R32_UINT,uint32,1,4) X(rg32_uint,R32G32_UINT,R32G32_UINT,uint32,2,8) X(rgba32_uint,R32G32B32A32_UINT,R32G32B32A32_UINT,uint32,4,16) \
 X(r32_sint,R32_SINT,R32_SINT,int32,1,4) X(rg32_sint,R32G32_SINT,R32G32_SINT,int32,2,8) X(rgba32_sint,R32G32B32A32_SINT,R32G32B32A32_SINT,int32,4,16) \
 X(r16_float,R16_FLOAT,R16_SFLOAT,float16,1,2) X(rg16_float,R16G16_FLOAT,R16G16_SFLOAT,float16,2,4) X(rgba16_float,R16G16B16A16_FLOAT,R16G16B16A16_SFLOAT,float16,4,8) \
 X(r16_uint,R16_UINT,R16_UINT,uint16,1,2) X(rg16_uint,R16G16_UINT,R16G16_UINT,uint16,2,4) X(rgba16_uint,R16G16B16A16_UINT,R16G16B16A16_UINT,uint16,4,8) \
 X(r16_sint,R16_SINT,R16_SINT,int16,1,2) X(rg16_sint,R16G16_SINT,R16G16_SINT,int16,2,4) X(rgba16_sint,R16G16B16A16_SINT,R16G16B16A16_SINT,int16,4,8) \
 X(r8_uint,R8_UINT,R8_UINT,uint8,1,1) X(rg8_uint,R8G8_UINT,R8G8_UINT,uint8,2,2) X(rgba8_uint,R8G8B8A8_UINT,R8G8B8A8_UINT,uint8,4,4) \
 X(r8_sint,R8_SINT,R8_SINT,int8,1,1) X(rg8_sint,R8G8_SINT,R8G8_SINT,int8,2,2) X(rgba8_sint,R8G8B8A8_SINT,R8G8B8A8_SINT,int8,4,4) \
 X(r8_unorm,R8_UNORM,R8_UNORM,uint8,1,1) X(rg8_unorm,R8G8_UNORM,R8G8_UNORM,uint8,2,2) X(rgba8_unorm,R8G8B8A8_UNORM,R8G8B8A8_UNORM,uint8,4,4) \
 X(r8_snorm,R8_SNORM,R8_SNORM,int8,1,1) X(rg8_snorm,R8G8_SNORM,R8G8_SNORM,int8,2,2) X(rgba8_snorm,R8G8B8A8_SNORM,R8G8B8A8_SNORM,int8,4,4)
namespace layout {
using json=nlohmann::json;
inline uint32_t array_size(const json& r) { return r.contains("descriptor_array")?r.at("descriptor_array").at("size").get<uint32_t>():1u; }
inline uint32_t array_index(const json& r) { return r.contains("descriptor_array")?r.at("descriptor_array").at("index").get<uint32_t>():0u; }
inline json compute_passes(const json& p,const char* artifact) {
    json result=json::array();
    if(p.contains("pipeline")&&p.at("pipeline").value("type","")=="compute_sequence") {
        const auto& pipeline=p.at("pipeline");
        for(const auto& pass:pipeline.at("passes")) {
            auto q=p; auto name=pass.at("name").get<std::string>(); const auto& stage=pipeline.at("stages").at(name);
            q[artifact]=stage.at("artifact"); q["entry"]=stage.at("entry"); q["pass_name"]=name;
            for(auto key:{"groups","elements"}) if(pass.contains(key)) { q.erase(key==std::string("groups")?"elements":"groups"); q[key]=pass.at(key); }
            result.push_back(std::move(q));
        }
        if(result.size()<2||result.size()>16) throw std::runtime_error("Compute sequences require 2..16 passes");
    } else { auto q=p; q["pass_name"]="compute"; result.push_back(std::move(q)); }
    return result;
}
inline std::string type(const json& r) { return r.value("type","structured_buffer"); }
inline uint32_t scalar_size(const std::string& dtype) {
    if(dtype=="uint8"||dtype=="int8") return 1;
    if(dtype=="uint16"||dtype=="int16"||dtype=="float16") return 2;
    if(dtype=="uint32"||dtype=="int32"||dtype=="float32") return 4;
    if(dtype=="uint64"||dtype=="int64"||dtype=="float64") return 8;
    throw std::runtime_error("Unsupported scalar dtype: "+dtype);
}
inline uint32_t stride(const json& r) { if(r.contains("stride")) return r.at("stride"); return scalar_size(r.value("dtype","uint32"))*r.value("components",1u); }
inline uint32_t binding(const json& r) {
    auto k=r.at("kind").get<std::string>(); uint32_t offset=k=="srv"?0:k=="uav"?32:k=="cbv"?64:k=="sampler"?96:UINT32_MAX;
    if(offset==UINT32_MAX) throw std::runtime_error("Unknown resource kind"); return r.at("register").get<uint32_t>()+offset;
}
inline std::string format(const json& r) {
    if(type(r)=="texture") return r.at("format");
    auto dtype=r.value("dtype","uint32"); uint32_t n=r.value("components",1u);
    return std::string(n==1?"r":n==2?"rg":n==4?"rgba":"unsupported")+(dtype=="float32"?"32_float":dtype=="int32"?"32_sint":"32_uint");
}
inline uint32_t format_bytes(const std::string& name) {
#define FORMAT_SIZE(key,dx,vk,dtype,channels,bytes) if(name==#key) return bytes;
    CYSF_FORMATS(FORMAT_SIZE)
#undef FORMAT_SIZE
    throw std::runtime_error("Unsupported resource format: "+name);
}
inline std::string format_dtype(const std::string& name) {
#define FORMAT_DTYPE(key,dx,vk,dtype,channels,bytes) if(name==#key) return #dtype;
    CYSF_FORMATS(FORMAT_DTYPE)
#undef FORMAT_DTYPE
    throw std::runtime_error("Unsupported resource format");
}
inline uint32_t format_components(const std::string& name) {
#define FORMAT_CHANNELS(key,dx,vk,dtype,channels,bytes) if(name==#key) return channels;
    CYSF_FORMATS(FORMAT_CHANNELS)
#undef FORMAT_CHANNELS
    throw std::runtime_error("Unsupported resource format");
}
inline json targets(const json& p) { return p.contains("targets")?p.at("targets"):json::array({p.at("target")}); }
inline uint32_t compare(const std::string& name) {
    const std::vector<std::string> names={"never","less","equal","less_equal","greater","not_equal","greater_equal","always"};
    for(uint32_t i=0;i<names.size();++i) if(name==names[i]) return i;
    throw std::runtime_error("Invalid comparison function");
}
inline uint32_t stencil(const std::string& name) {
    const std::vector<std::string> names={"keep","zero","replace","increment_clamp","decrement_clamp","invert","increment_wrap","decrement_wrap"};
    for(uint32_t i=0;i<names.size();++i) if(name==names[i]) return i;
    throw std::runtime_error("Invalid stencil operation");
}
inline uint32_t blend_op(const std::string& name) {
    const std::vector<std::string> names={"add","subtract","reverse_subtract","min","max"};
    for(uint32_t i=0;i<names.size();++i) if(name==names[i]) return i;
    throw std::runtime_error("Invalid blend operation");
}
inline uint32_t write_mask(const json& blend) {
    uint32_t result=0; for(char c:blend.value("write_mask","rgba")) { auto i=std::string("rgba").find(c); if(i==std::string::npos) throw std::runtime_error("Invalid color mask"); result|=1u<<i; } return result;
}
inline json ray_layout(const json& p) {
    json result;
    if(p.contains("ray_layout")) result=p.at("ray_layout");
    else {
        json group={{"name","CysfHitGroup_default"},{"closesthit","closesthit"}};
        for(auto kind:{"anyhit","intersection"}) if(p.at("stages").contains(kind)) group[kind]=kind;
        result={{"hit_groups",json::array({group})},{"raygeneration",json::array({{{"shader","raygeneration"},{"constants",json::array()}}})},
            {"miss",json::array({{{"shader","miss"},{"constants",json::array()}}})},{"hit",json::array({{{"shader","CysfHitGroup_default"},{"constants",json::array()}}})},{"callable",json::array()}};
        if(p.at("stages").contains("callable")) result["callable"].push_back({{"shader","callable"},{"constants",json::array()}});
    }
    auto count=p.contains("local_constants")?p.at("local_constants").at("count").get<uint32_t>():0;
    if(count>32||result.at("hit_groups").empty()||result.at("hit_groups").size()>32||result.at("raygeneration").size()!=1) throw std::runtime_error("Ray table sizes exceed replay contract");
    for(auto kind:{"raygeneration","miss","hit","callable"}) {
        auto& records=result.at(kind); if(records.size()>uint32_t(std::string(kind)=="hit"?64:32)||(records.empty()&&std::string(kind)!="callable")) throw std::runtime_error("Invalid ray table record count");
        for(auto& r:records) if(r.at("constants").size()!=count) throw std::runtime_error("Shader record constants differ from declared local root size");
    }
    return result;
}

}
