#pragma once
static void check_spv_field(const SpvReflectBlockVariable& member,const json& field) {
    auto dtype=field.value("dtype","uint32"); auto flags=member.type_description?member.type_description->type_flags:0;
    uint32_t components=std::max(1u,member.numeric.vector.component_count);
    if(member.numeric.scalar.width!=layout::scalar_size(dtype)*8||components!=field.value("components",1u)||
       bool(flags&SPV_REFLECT_TYPE_FLAG_FLOAT)!=(dtype.find("float")==0)||
       (dtype.find("float")!=0&&bool(member.numeric.scalar.signedness)!=(dtype.find("int")==0))||member.member_count)
        throw std::runtime_error("Reflected buffer dtype/components differ from project");
}
static void check_spv_image_type(const SpvReflectDescriptorBinding& binding,const std::string& format) {
    auto dtype=layout::format_dtype(format); bool floating=dtype.find("float")==0||format.find("norm")!=std::string::npos;
    auto* type=binding.type_description;
    if(!type||type->traits.numeric.scalar.width!=32||bool(type->type_flags&SPV_REFLECT_TYPE_FLAG_FLOAT)!=floating||
       (!floating&&bool(type->traits.numeric.scalar.signedness)!=(dtype.find("int")==0))) throw std::runtime_error("Texture/typed buffer numeric type differs from reflected shader");
}
static void check_spv_bindings(const SpvReflectShaderModule& module,const json& p) {
    auto& resources=p.at("resources"); if(resources.size()>64) throw std::runtime_error("At most 64 resource bindings");
    std::set<std::pair<uint32_t,uint32_t>> declared;
    for(auto& r:resources) {
        if(layout::type(r)=="vertex_buffer"||layout::type(r)=="index_buffer") continue;
        if(r.at("register").get<uint32_t>()+layout::array_size(r)>32||r.value("space",0u)>7||!declared.insert({r.value("space",0u),layout::binding(r)+layout::array_index(r)}).second) throw std::runtime_error("Invalid/duplicate resource binding");
    }
    for(uint32_t i=0;i<module.descriptor_binding_count;++i) {
        auto& b=module.descriptor_bindings[i]; bool found=false;
        if(!b.count) throw std::runtime_error("Unbounded descriptor arrays are not enabled");
        if(b.set==0&&b.binding==64&&b.descriptor_type==SPV_REFLECT_DESCRIPTOR_TYPE_UNIFORM_BUFFER&&!p.at("constants").empty()) {
            if(b.block.padded_size>p.at("constants").size()*4) throw std::runtime_error("Constants do not cover the reflected cbuffer"); found=true;
        } else for(auto& r:resources) {
            if(layout::type(r)=="vertex_buffer"||layout::type(r)=="index_buffer") continue;
            if(b.set!=r.value("space",0u)||b.binding!=layout::binding(r)||b.count!=layout::array_size(r)) continue;
            auto type=layout::type(r); bool srv=r.at("kind")=="srv";
            if(type=="acceleration_structure"&&srv&&b.descriptor_type==SPV_REFLECT_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR) { found=true; break; }
            if(type=="sampler"&&b.descriptor_type==SPV_REFLECT_DESCRIPTOR_TYPE_SAMPLER) { found=true; break; }
            if(type=="constant_buffer"&&b.descriptor_type==SPV_REFLECT_DESCRIPTOR_TYPE_UNIFORM_BUFFER) {
                if(b.block.padded_size>r.at("byte_size").get<uint32_t>()) throw std::runtime_error("Constant buffer resource does not cover reflected cbuffer"); found=true; break;
            }
            if(type=="texture") {
                auto expected=srv?SPV_REFLECT_DESCRIPTOR_TYPE_SAMPLED_IMAGE:SPV_REFLECT_DESCRIPTOR_TYPE_STORAGE_IMAGE;
                if(b.descriptor_type!=expected) throw std::runtime_error("Texture read/write descriptor differs");
                auto dim=r.at("dimension").get<std::string>(); auto spv_dim=dim=="1d"?SpvDim1D:dim=="3d"?SpvDim3D:dim=="cube"?SpvDimCube:SpvDim2D;
                bool array=r.value("layers",1u)>(dim=="cube"?6u:1u);
                if(b.image.dim!=spv_dim||bool(b.image.arrayed)!=array||b.image.ms) throw std::runtime_error("Texture dimensions/array/multisampling differ from shader");
                check_spv_image_type(b,r.at("format"));
                found=true; break;
            }
            if(type=="typed_buffer") {
                if(b.descriptor_type!=(srv?SPV_REFLECT_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER:SPV_REFLECT_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER)) throw std::runtime_error("Typed buffer descriptor differs"); check_spv_image_type(b,layout::format(r)); found=true; break;
            }
            if(type!="structured_buffer"&&type!="byte_address_buffer") throw std::runtime_error("Unsupported resource category");
            if(b.descriptor_type!=SPV_REFLECT_DESCRIPTOR_TYPE_STORAGE_BUFFER||b.block.member_count!=1) throw std::runtime_error("Expected a declared structured/raw buffer descriptor");
            auto& member=b.block.members[0]; uint32_t stride=member.array.stride?member.array.stride:(member.type_description?member.type_description->traits.array.stride:0);
            if(member.offset||stride!=layout::stride(r)) throw std::runtime_error("Structured/raw buffer stride differs from project");
            if(srv!=(b.resource_type==SPV_REFLECT_RESOURCE_FLAG_SRV)) throw std::runtime_error("Read/write resource kind differs from project");
            if(r.value("dtype","")=="struct") {
                if(member.member_count!=r.at("fields").size()) throw std::runtime_error("Structured field count differs");
                for(auto& f:r.at("fields")) {
                    bool matched=false;
                    for(uint32_t j=0;j<member.member_count;++j) if(f.at("name")==member.members[j].name) {
                        if(member.members[j].offset!=f.at("offset").get<uint32_t>()) throw std::runtime_error("Structured field offset differs"); check_spv_field(member.members[j],f); matched=true; break;
                    }
                    if(!matched) throw std::runtime_error("Structured field name differs");
                }
            } else check_spv_field(member,r);
            found=true; break;
        }
        if(!found) throw std::runtime_error("Undeclared/unsupported Vulkan descriptor binding "+std::to_string(b.binding)+" set "+std::to_string(b.set)+(b.descriptor_type==SPV_REFLECT_DESCRIPTOR_TYPE_UNIFORM_BUFFER?" (cbuffer)":""));
    }
}
