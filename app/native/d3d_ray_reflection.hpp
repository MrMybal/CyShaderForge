#pragma once
static json reflect_dxil_library(const std::vector<char>& bytes,const json& p,const std::string& stage) {
    auto dll=LoadLibraryW(path(p.at("dxcompiler")).c_str()); if(!dll) throw std::runtime_error("Cannot load DXC for ray library reflection");
    auto create=reinterpret_cast<DxcCreateInstanceProc>(GetProcAddress(dll,"DxcCreateInstance")); if(!create) throw std::runtime_error("DXC factory unavailable");
    ComPtr<IDxcUtils> utils; check(create(CLSID_DxcUtils,IID_PPV_ARGS(&utils)),"Create DXC utils"); ComPtr<IDxcBlobEncoding> blob;
    check(utils->CreateBlob(bytes.data(),UINT32(bytes.size()),0,&blob),"Load ray DXIL bytes"); ComPtr<IDxcContainerReflection> container;
    check(create(CLSID_DxcContainerReflection,IID_PPV_ARGS(&container)),"Create DXIL container reflection"); check(container->Load(blob.Get()),"Load ray DXIL container");
    UINT32 part=0; constexpr UINT32 kind=UINT32('D')|(UINT32('X')<<8)|(UINT32('I')<<16)|(UINT32('L')<<24);
    check(container->FindFirstPartKind(kind,&part),"Find ray DXIL part"); ComPtr<ID3D12LibraryReflection> library;
    check(container->GetPartReflection(part,IID_PPV_ARGS(&library)),"Reflect DXIL library"); D3D12_LIBRARY_DESC desc{}; check(library->GetDesc(&desc),"Ray library descriptor");
    std::map<std::string,UINT> kinds={{"raygeneration",7},{"intersection",8},{"anyhit",9},{"closesthit",10},{"miss",11},{"callable",12}};
    UINT ray_exports=0; json functions=json::array();
    for(UINT i=0;i<desc.FunctionCount;++i) {
        auto* function=library->GetFunctionByIndex(i); D3D12_FUNCTION_DESC fd{}; check(function->GetDesc(&fd),"Ray function descriptor");
        UINT shader_kind=D3D12_SHVER_GET_TYPE(fd.Version);
        if(shader_kind>=7&&shader_kind<=12) { if(shader_kind!=kinds.at(stage)) throw std::runtime_error("Ray function stage differs from project source.stage"); ++ray_exports; }
        check_dx_bindings(function,fd.BoundResources,p);
        functions.push_back({{"name",fd.Name?fd.Name:""},{"shader_kind",shader_kind},{"bound_resources",fd.BoundResources}});
    }
    if(ray_exports!=1) throw std::runtime_error("Each ray library must export exactly one annotated ray entry");
    return {{"stage",stage},{"functions",functions}};
}
