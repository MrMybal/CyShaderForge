#pragma once
#include "resource_layout.hpp"
static void check_dx_type(ID3D12ShaderReflectionType* type,const json& field) {
    D3D12_SHADER_TYPE_DESC t{}; check(type->GetDesc(&t),"Reflect buffer element type");
    auto dtype=field.value("dtype","uint32");
    bool valid=(dtype=="float32"&&t.Type==D3D_SVT_FLOAT)||(dtype=="uint32"&&t.Type==D3D_SVT_UINT)||(dtype=="int32"&&t.Type==D3D_SVT_INT)||
        (dtype=="float64"&&t.Type==D3D_SVT_DOUBLE)||(dtype=="uint64"&&t.Type==D3D_SVT_UINT64)||(dtype=="int64"&&t.Type==D3D_SVT_INT64)||
        (dtype=="float16"&&t.Type==D3D_SVT_FLOAT16)||(dtype=="uint16"&&t.Type==D3D_SVT_UINT16)||(dtype=="int16"&&t.Type==D3D_SVT_INT16);
    if(!valid||t.Members||t.Elements||t.Rows>1||t.Columns!=field.value("components",1u)) throw std::runtime_error("Reflected structured field dtype/components differ from project");
}
template<class Reflect> static void check_dx_bindings(Reflect* reflect,UINT count,const json& p) {
    for(UINT i=0;i<count;++i) {
        D3D12_SHADER_INPUT_BIND_DESC b{}; check(reflect->GetResourceBindingDesc(i,&b),"Shader binding"); bool found=false;
        if(b.Type==D3D_SIT_CBUFFER&&b.BindPoint==0&&b.Space==0&&b.BindCount==1&&!p.at("constants").empty()) {
            D3D12_SHADER_BUFFER_DESC d{}; check(reflect->GetConstantBufferByName(b.Name)->GetDesc(&d),"Root cbuffer desc");
            if(d.Size>p.at("constants").size()*4) throw std::runtime_error("Root constants too small for reflected cbuffer"); found=true;
        } else if(b.Type==D3D_SIT_CBUFFER&&p.contains("pipeline")&&p.at("pipeline").contains("local_constants")&&b.BindPoint==p["pipeline"]["local_constants"]["register"]&&b.Space==p["pipeline"]["local_constants"]["space"]&&b.BindCount==1) {
            auto* buffer=reflect->GetConstantBufferByName(b.Name); D3D12_SHADER_BUFFER_DESC d{}; check(buffer->GetDesc(&d),"Local constants reflection");
            if(d.Size>p["pipeline"]["local_constants"]["count"].get<UINT>()*4) throw std::runtime_error("Local cbuffer exceeds declared record data");
            UINT offset=0; for(UINT variable=0;variable<d.Variables;++variable) {
                auto* v=buffer->GetVariableByIndex(variable); D3D12_SHADER_VARIABLE_DESC vd{}; D3D12_SHADER_TYPE_DESC td{};
                check(v->GetDesc(&vd),"Local constant variable"); check(v->GetType()->GetDesc(&td),"Local constant type");
                if(td.Type!=D3D_SVT_UINT||td.Members||td.Elements||td.Rows!=1||vd.StartOffset!=offset) throw std::runtime_error("Local records require densely packed uint32 scalar/vector fields"); offset+=td.Columns*4;
            }
            found=true;
        } else for(auto& r:p.at("resources")) {
            if(b.BindPoint!=r.at("register").get<UINT>()||b.Space!=r.value("space",0u)||b.BindCount!=layout::array_size(r)) continue;
            auto type=layout::type(r); auto kind=r.at("kind").get<std::string>(); bool srv=kind=="srv",uav=kind=="uav";
            if(type=="acceleration_structure"&&srv&&b.Type==D3D_SIT_RTACCELERATIONSTRUCTURE) { found=true; break; }
            if(type=="sampler"&&b.Type==D3D_SIT_SAMPLER) { found=true; break; }
            if(type=="constant_buffer"&&b.Type==D3D_SIT_CBUFFER) {
                D3D12_SHADER_BUFFER_DESC d{}; check(reflect->GetConstantBufferByName(b.Name)->GetDesc(&d),"Cbuffer resource desc");
                if(d.Size>r.at("byte_size").get<UINT>()) throw std::runtime_error("Constant buffer resource too small"); found=true; break;
            }
            if(type=="byte_address_buffer"&&((srv&&b.Type==D3D_SIT_BYTEADDRESS)||(uav&&b.Type==D3D_SIT_UAV_RWBYTEADDRESS))) { found=true; break; }
            if(type=="typed_buffer"&&b.Dimension==D3D_SRV_DIMENSION_BUFFER&&((srv&&b.Type==D3D_SIT_TEXTURE)||(uav&&b.Type==D3D_SIT_UAV_RWTYPED))) {
                auto dtype=r.value("dtype","uint32"); if((dtype=="float32"&&b.ReturnType!=D3D_RETURN_TYPE_FLOAT)||(dtype=="int32"&&b.ReturnType!=D3D_RETURN_TYPE_SINT)||(dtype=="uint32"&&b.ReturnType!=D3D_RETURN_TYPE_UINT)) throw std::runtime_error("Typed buffer numeric type changed"); found=true; break;
            }
            if(type=="texture"&&((srv&&b.Type==D3D_SIT_TEXTURE)||(uav&&b.Type==D3D_SIT_UAV_RWTYPED))) {
                auto dim=r.at("dimension").get<std::string>(); auto layers=r.value("layers",1u);
                auto expected=dim=="1d"?(layers>1?D3D_SRV_DIMENSION_TEXTURE1DARRAY:D3D_SRV_DIMENSION_TEXTURE1D):dim=="3d"?D3D_SRV_DIMENSION_TEXTURE3D:dim=="cube"?(layers>6?D3D_SRV_DIMENSION_TEXTURECUBEARRAY:D3D_SRV_DIMENSION_TEXTURECUBE):(layers>1?D3D_SRV_DIMENSION_TEXTURE2DARRAY:D3D_SRV_DIMENSION_TEXTURE2D);
                if(b.Dimension!=expected) throw std::runtime_error("Texture dimension/array layout differs from reflected shader");
                auto dtype=layout::format_dtype(r.at("format")); auto format=r.at("format").get<std::string>();
                bool fp=dtype.find("float")==0||format.find("norm")!=std::string::npos;
                if(fp?(b.ReturnType!=D3D_RETURN_TYPE_FLOAT):(dtype.find("uint")==0?b.ReturnType!=D3D_RETURN_TYPE_UINT:b.ReturnType!=D3D_RETURN_TYPE_SINT)) throw std::runtime_error("Texture numeric type differs from shader"); found=true; break;
            }
            if(type=="structured_buffer"&&((srv&&b.Type==D3D_SIT_STRUCTURED)||(uav&&b.Type==D3D_SIT_UAV_RWSTRUCTURED))) {
                if(b.NumSamples!=layout::stride(r)) throw std::runtime_error("Structured buffer stride differs from shader");
                // DXC exposes structured descriptor-array element types under Name[0].
                auto reflection_name=std::string(b.Name)+(b.BindCount>1?"[0]":"");
                auto element=reflect->GetConstantBufferByName(reflection_name.c_str())->GetVariableByIndex(0)->GetType();
                if(r.value("dtype","")=="struct") {
                    D3D12_SHADER_TYPE_DESC d{}; check(element->GetDesc(&d),"Structured element layout");
                    if(d.Members!=r.at("fields").size()) throw std::runtime_error("Structured field count differs");
                    for(auto& field:r.at("fields")) {
                        auto member=element->GetMemberTypeByName(field.at("name").get<std::string>().c_str()); D3D12_SHADER_TYPE_DESC member_desc{};
                        check(member->GetDesc(&member_desc),"Structured member"); if(member_desc.Offset!=field.at("offset").get<UINT>()) throw std::runtime_error("Structured field offset differs"); check_dx_type(member,field);
                    }
                } else check_dx_type(element,r);
                found=true; break;
            }
        }
        if(!found) throw std::runtime_error(std::string("Unsupported/undeclared shader binding: ")+b.Name);
    }
}
static std::array<UINT,3> reflect_dxil(const std::vector<char>& dxil,const json& p,bool compute=true,const std::string& stage="",json* stage_info=nullptr) {
    auto dll=LoadLibraryW(path(p.at("dxcompiler")).c_str()); if(!dll) throw std::runtime_error("Cannot load dxcompiler.dll");
    auto create=reinterpret_cast<DxcCreateInstanceProc>(GetProcAddress(dll,"DxcCreateInstance")); if(!create) throw std::runtime_error("DxcCreateInstance missing");
    ComPtr<IDxcUtils> utils; check(create(CLSID_DxcUtils,IID_PPV_ARGS(&utils)),"DXC utils");
    ComPtr<IDxcBlobEncoding> blob; check(utils->CreateBlob(dxil.data(),UINT32(dxil.size()),0,&blob),"DXC blob");
    ComPtr<IDxcContainerReflection> container; check(create(CLSID_DxcContainerReflection,IID_PPV_ARGS(&container)),"DXC reflection");
    check(container->Load(blob.Get()),"Load DXIL"); UINT32 part=0;
    constexpr UINT32 dxilPart=UINT32('D')|(UINT32('X')<<8)|(UINT32('I')<<16)|(UINT32('L')<<24);
    check(container->FindFirstPartKind(dxilPart,&part),"Find DXIL part"); ComPtr<ID3D12ShaderReflection> reflect;
    check(container->GetPartReflection(part,IID_PPV_ARGS(&reflect)),"Reflect DXIL shader");
    if(stage=="mesh"||stage=="amplification") {
        // PSVRuntimeInfo is additive: its 24-byte v0 union prefix and 36-byte
        // v1 stage/topology prefix are stable. Read bounded little-endian values
        // instead of depending on private DXC headers or C++ struct packing.
        constexpr UINT32 psvPart=UINT32('P')|(UINT32('S')<<8)|(UINT32('V')<<16)|(UINT32('0')<<24);
        UINT32 psv_index=0; check(container->FindFirstPartKind(psvPart,&psv_index),"Find mesh PSV metadata"); ComPtr<IDxcBlob> psv; check(container->GetPartContent(psv_index,&psv),"Read mesh PSV metadata");
        auto* bytes=static_cast<const uint8_t*>(psv->GetBufferPointer()); size_t size=psv->GetBufferSize();
        auto u32=[&](size_t offset) { if(offset>size||size-offset<4) throw std::runtime_error("Truncated mesh PSV metadata"); UINT32 value; std::memcpy(&value,bytes+offset,4); return value; };
        auto info_size=u32(0); if(info_size<36||info_size>size-4||bytes[28]!=(stage=="mesh"?13:14)) throw std::runtime_error("Unsupported or inconsistent mesh PSV metadata");
        if(bytes[29]) throw std::runtime_error("Mesh multiview replay is not implemented");
        UINT32 payload=u32(stage=="mesh"?12:4); if(payload>16384) throw std::runtime_error("Mesh/task payload exceeds D3D12 limit");
        json info={{"payload_bytes",payload},{"psv_runtime_info_bytes",info_size}};
        if(stage=="mesh") {
            if(payload&&!p.at("pipeline").at("stages").contains("amplification")) throw std::runtime_error("Mesh payload input requires a linked amplification shader");
            UINT32 shared=u32(4); if(UINT64(shared)+payload>28672) throw std::runtime_error("Mesh shared memory plus payload exceeds D3D12 limit");
            UINT16 vertices=0,primitives=0; std::memcpy(&vertices,bytes+16,2); std::memcpy(&primitives,bytes+18,2);
            info.update({{"shared_memory_bytes",shared},{"max_output_vertices",vertices},{"max_output_primitives",primitives},{"output_topology",bytes[31]}});
        }
        if(stage_info) *stage_info=info;
    }
    std::array<UINT,3> threads{}; if(compute||stage=="mesh"||stage=="amplification") {
        reflect->GetThreadGroupSize(&threads[0],&threads[1],&threads[2]);
        if(!threads[0]||!threads[1]||!threads[2]||UINT64(threads[0])*threads[1]*threads[2]>(compute?1024:128)) throw std::runtime_error("Invalid compute/mesh/amplification thread group");
    }
    D3D12_SHADER_DESC sd{}; check(reflect->GetDesc(&sd),"Shader desc");
    if(stage=="pixel") for(UINT i=0;i<sd.OutputParameters;++i) {
        D3D12_SIGNATURE_PARAMETER_DESC output{}; check(reflect->GetOutputParameterDesc(i,&output),"Pixel output signature");
        if(output.SystemValueType==D3D_NAME_STENCIL_REF) throw std::runtime_error("Shader stencil reference export is not enabled; use fixed stencil_reference state");
        if((output.SystemValueType==D3D_NAME_DEPTH||output.SystemValueType==D3D_NAME_DEPTH_GREATER_EQUAL||output.SystemValueType==D3D_NAME_DEPTH_LESS_EQUAL)&&!p.at("pipeline").contains("depth_stencil")) throw std::runtime_error("Depth/stencil outputs require a depth/stencil replay context");
        if(output.SystemValueType==D3D_NAME_TARGET) {
            auto targets=layout::targets(p.at("pipeline")); if(output.SemanticIndex>=targets.size()) throw std::runtime_error("Multiple render targets require declared attachments for every pixel output");
            auto format=targets.at(output.SemanticIndex).at("format").get<std::string>(); auto dtype=layout::format_dtype(format); bool fp=dtype.find("float")==0||format.find("norm")!=std::string::npos;
            if(fp?output.ComponentType!=D3D_REGISTER_COMPONENT_FLOAT32:dtype.find("uint")==0?output.ComponentType!=D3D_REGISTER_COMPONENT_UINT32:output.ComponentType!=D3D_REGISTER_COMPONENT_SINT32) throw std::runtime_error("Pixel output numeric type differs from render target format");
        }
    }
    check_dx_bindings(reflect.Get(),sd.BoundResources,p);
    return threads;
}
