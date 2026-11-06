#pragma once
#include "resource_layout.hpp"
#include "d3d_ray.hpp"
static DXGI_FORMAT dxgi_format(const std::string& name) {
#define DX_FORMAT(key,dx,vk,dtype,channels,bytes) if(name==#key) return DXGI_FORMAT_##dx;
    CYSF_FORMATS(DX_FORMAT)
#undef DX_FORMAT
    throw std::runtime_error("Unsupported DXGI format: "+name);
}
struct Resource {
    json config; std::vector<char> bytes;
    ComPtr<ID3D12Resource> gpu,upload,readback;
    std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> footprints; UINT64 copy_bytes=0;
    bool texture=false; D3D12_RESOURCE_STATES state{};
    std::unique_ptr<D3DRayScene> ray;
};
struct ResourceSet {
    Gpu& g; std::vector<Resource> resources; std::vector<UINT> constants;
    ComPtr<ID3D12DescriptorHeap> heap,sampler_heap; ComPtr<ID3D12RootSignature> root;
    UINT data_parameter=UINT_MAX,sampler_parameter=UINT_MAX,constants_parameter=UINT_MAX;
    explicit ResourceSet(Gpu& gpu,const json& p):g(gpu),constants(p.at("constants").get<std::vector<UINT>>()) {
        if(constants.size()>32) throw std::runtime_error("At most 32 DWORD constants");
        auto rr=p.at("resources").get<std::vector<json>>(); if(rr.size()>64) throw std::runtime_error("At most 64 resource bindings");
        std::sort(rr.begin(),rr.end(),[](const json& a,const json& b) {
            return std::make_tuple(a.at("kind").get<std::string>(),a.value("space",0u),a.at("register").get<UINT>(),layout::array_index(a))<
                   std::make_tuple(b.at("kind").get<std::string>(),b.value("space",0u),b.at("register").get<UINT>(),layout::array_index(b));
        });
        std::vector<D3D12_DESCRIPTOR_RANGE> ranges,samplers;
        for(auto& r:rr) {
            if(layout::type(r)=="vertex_buffer"||layout::type(r)=="index_buffer") continue;
            if(layout::array_index(r)) continue;
            D3D12_DESCRIPTOR_RANGE range{}; auto kind=r.at("kind").get<std::string>();
            range.RangeType=kind=="srv"?D3D12_DESCRIPTOR_RANGE_TYPE_SRV:kind=="uav"?D3D12_DESCRIPTOR_RANGE_TYPE_UAV:kind=="cbv"?D3D12_DESCRIPTOR_RANGE_TYPE_CBV:D3D12_DESCRIPTOR_RANGE_TYPE_SAMPLER;
            range.NumDescriptors=layout::array_size(r); range.BaseShaderRegister=r.at("register"); range.RegisterSpace=r.value("space",0u); range.OffsetInDescriptorsFromTableStart=D3D12_DESCRIPTOR_RANGE_OFFSET_APPEND;
            (kind=="sampler"?samplers:ranges).push_back(range);
        }
        UINT sampler_count=0; for(auto& r:samplers) sampler_count+=r.NumDescriptors;
        if(sampler_count>16) throw std::runtime_error("At most 16 sampler descriptors per stage");
        std::vector<D3D12_ROOT_PARAMETER> params;
        auto table=[&](std::vector<D3D12_DESCRIPTOR_RANGE>& values,UINT& index,ComPtr<ID3D12DescriptorHeap>& target,D3D12_DESCRIPTOR_HEAP_TYPE type) {
            if(values.empty()) return;
            D3D12_DESCRIPTOR_HEAP_DESC hd{}; for(auto& r:values) hd.NumDescriptors+=r.NumDescriptors; hd.Type=type; hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
            check(g.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&target)),"Create resource descriptor heap");
            D3D12_ROOT_PARAMETER rp{}; rp.ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE; rp.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
            rp.DescriptorTable.NumDescriptorRanges=UINT(values.size()); rp.DescriptorTable.pDescriptorRanges=values.data(); index=UINT(params.size()); params.push_back(rp);
        };
        table(ranges,data_parameter,heap,D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV); table(samplers,sampler_parameter,sampler_heap,D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
        if(!constants.empty()) {
            D3D12_ROOT_PARAMETER rp{}; rp.ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS; rp.Constants.Num32BitValues=UINT(constants.size());
            rp.Constants.ShaderRegister=0; rp.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL; constants_parameter=UINT(params.size()); params.push_back(rp);
        }
        D3D12_ROOT_SIGNATURE_DESC rs{}; rs.NumParameters=UINT(params.size()); rs.pParameters=params.data(); rs.Flags=p.contains("pipeline")&&(p.at("pipeline").value("type","")=="raytracing"||p.at("pipeline").at("stages").contains("mesh"))?D3D12_ROOT_SIGNATURE_FLAG_NONE:D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        ComPtr<ID3DBlob> signature,errors; auto hr=D3D12SerializeRootSignature(&rs,D3D_ROOT_SIGNATURE_VERSION_1,&signature,&errors);
        if(FAILED(hr)&&errors) throw std::runtime_error(std::string(static_cast<const char*>(errors->GetBufferPointer()),errors->GetBufferSize()));
        check(hr,"Serialize resource root signature"); check(g.device->CreateRootSignature(0,signature->GetBufferPointer(),signature->GetBufferSize(),IID_PPV_ARGS(&root)),"Create resource root signature");
        UINT data_index=0,sampler_index=0;
        for(const auto& r:rr) {
            auto type=layout::type(r); bool uav=r.at("kind")=="uav",cbv=type=="constant_buffer";
            if(type=="sampler") {
                D3D12_SAMPLER_DESC d{}; d.Filter=r.value("filter","point")=="linear"?D3D12_FILTER_MIN_MAG_MIP_LINEAR:D3D12_FILTER_MIN_MAG_MIP_POINT;
                auto address=r.value("address","clamp"); d.AddressU=d.AddressV=d.AddressW=address=="repeat"?D3D12_TEXTURE_ADDRESS_MODE_WRAP:address=="mirror"?D3D12_TEXTURE_ADDRESS_MODE_MIRROR:D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
                d.MaxAnisotropy=1; d.ComparisonFunc=D3D12_COMPARISON_FUNC_NEVER; d.MinLOD=r.value("min_lod",0.f); d.MaxLOD=r.value("max_lod",16.f);
                auto handle=sampler_heap->GetCPUDescriptorHandleForHeapStart(); handle.ptr+=SIZE_T(sampler_index++)*g.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
                g.device->CreateSampler(&d,handle); continue;
            }
            Resource item; item.config=r; item.bytes=read(path(r.at("input"))); item.texture=type=="texture";
            if(item.bytes.empty()||item.bytes.size()>512ull*1024*1024) throw std::runtime_error("Resource byte size out of range");
            item.copy_bytes=item.bytes.size();
            if(type=="acceleration_structure") {
                item.ray=std::make_unique<D3DRayScene>(g,r,item.bytes);
                auto handle=heap->GetCPUDescriptorHandleForHeapStart(); handle.ptr+=SIZE_T(data_index++)*g.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
                D3D12_SHADER_RESOURCE_VIEW_DESC d{}; d.ViewDimension=D3D12_SRV_DIMENSION_RAYTRACING_ACCELERATION_STRUCTURE; d.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING; d.RaytracingAccelerationStructure.Location=item.ray->tlas->GetGPUVirtualAddress();
                g.device->CreateShaderResourceView(nullptr,&d,handle); resources.push_back(std::move(item)); continue;
            }
            if(item.texture) {
                auto extent=r.at("extent").get<std::vector<UINT>>(); if(extent.size()!=3) throw std::runtime_error("3D texture extent required");
                D3D12_RESOURCE_DESC d{}; auto dim=r.at("dimension").get<std::string>();
                d.Dimension=dim=="1d"?D3D12_RESOURCE_DIMENSION_TEXTURE1D:dim=="3d"?D3D12_RESOURCE_DIMENSION_TEXTURE3D:D3D12_RESOURCE_DIMENSION_TEXTURE2D;
                d.Width=extent[0]; d.Height=extent[1]; d.DepthOrArraySize=UINT16(dim=="3d"?extent[2]:r.value("layers",1u)); d.MipLevels=UINT16(r.value("mip_levels",1u));
                d.Format=dxgi_format(r.at("format")); d.SampleDesc.Count=1; d.Flags=uav?D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS:D3D12_RESOURCE_FLAG_NONE;
                D3D12_FEATURE_DATA_FORMAT_SUPPORT support{d.Format}; check(g.device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&support,sizeof(support)),"Query texture format");
                if(uav&&!(support.Support1&D3D12_FORMAT_SUPPORT1_TYPED_UNORDERED_ACCESS_VIEW)) throw std::runtime_error("Texture storage format unsupported by device");
                D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT;
                check(g.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,D3D12_RESOURCE_STATE_COPY_DEST,nullptr,IID_PPV_ARGS(&item.gpu)),"Create texture");
                auto subs=r.at("subresources"); item.footprints.resize(subs.size()); g.device->GetCopyableFootprints(&d,0,UINT(subs.size()),0,item.footprints.data(),nullptr,nullptr,&item.copy_bytes);
            } else {
                if(item.bytes.size()%(type=="index_buffer"?layout::scalar_size(r.at("dtype")):4)) throw std::runtime_error("Buffer byte alignment invalid");
                if(cbv) item.copy_bytes=(item.copy_bytes+255)&~255ull;
                item.gpu=g.buffer(item.copy_bytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST,uav);
            }
            item.upload=g.buffer(item.copy_bytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
            void* data=nullptr; check(item.upload->Map(0,&emptyRange,&data),"Map resource upload"); std::memset(data,0,size_t(item.copy_bytes));
            if(item.texture) {
                for(size_t i=0;i<item.footprints.size();++i) {
                    auto& f=item.footprints[i]; auto& sub=r.at("subresources")[i]; auto extent=sub.at("extent").get<std::vector<UINT>>();
                    UINT64 row=UINT64(extent[0])*layout::format_bytes(r.at("format")); UINT64 offset=sub.at("offset");
                    for(UINT z=0;z<extent[2];++z) for(UINT y=0;y<extent[1];++y)
                        std::memcpy(static_cast<char*>(data)+f.Offset+(UINT64(z)*extent[1]+y)*f.Footprint.RowPitch,item.bytes.data()+offset+(UINT64(z)*extent[1]+y)*row,size_t(row));
                }
            } else std::memcpy(data,item.bytes.data(),item.bytes.size());
            item.upload->Unmap(0,nullptr);
            copy(item,false);
            item.state=cbv||type=="vertex_buffer"?D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER:type=="index_buffer"?D3D12_RESOURCE_STATE_INDEX_BUFFER:uav?D3D12_RESOURCE_STATE_UNORDERED_ACCESS:D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE;
            g.transition(item.gpu.Get(),D3D12_RESOURCE_STATE_COPY_DEST,item.state);
            if(uav) item.readback=g.buffer(item.copy_bytes,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
            if(type=="vertex_buffer"||type=="index_buffer") { resources.push_back(std::move(item)); continue; }
            auto handle=heap->GetCPUDescriptorHandleForHeapStart(); handle.ptr+=SIZE_T(data_index++)*g.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
            if(cbv) {
                D3D12_CONSTANT_BUFFER_VIEW_DESC d{item.gpu->GetGPUVirtualAddress(),UINT(item.copy_bytes)}; g.device->CreateConstantBufferView(&d,handle);
            } else if(item.texture) {
                auto dim=r.at("dimension").get<std::string>(); UINT layers=r.value("layers",1u),mips=r.value("mip_levels",1u);
                // A storage image view addresses one mip; sampled views expose the full chain.
                if(uav&&mips!=1) throw std::runtime_error("Writable textures currently require one mip per resource view");
                if(uav) {
                    D3D12_UNORDERED_ACCESS_VIEW_DESC d{}; d.Format=dxgi_format(r.at("format"));
                    if(dim=="3d") { d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE3D; d.Texture3D.WSize=r.at("extent")[2]; }
                    else if(dim=="1d"&&layers==1) d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE1D;
                    else if(dim=="1d") { d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE1DARRAY; d.Texture1DArray.ArraySize=layers; }
                    else if(layers==1) d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;
                    else { d.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2DARRAY; d.Texture2DArray.ArraySize=layers; }
                    g.device->CreateUnorderedAccessView(item.gpu.Get(),nullptr,&d,handle);
                } else {
                    D3D12_SHADER_RESOURCE_VIEW_DESC d{}; d.Format=dxgi_format(r.at("format")); d.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
                    if(dim=="cube"&&layers==6) { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURECUBE; d.TextureCube.MipLevels=mips; }
                    else if(dim=="cube") { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURECUBEARRAY; d.TextureCubeArray.MipLevels=mips; d.TextureCubeArray.NumCubes=layers/6; }
                    else if(dim=="3d") { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE3D; d.Texture3D.MipLevels=mips; }
                    else if(dim=="1d"&&layers==1) { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE1D; d.Texture1D.MipLevels=mips; }
                    else if(dim=="1d") { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE1DARRAY; d.Texture1DArray.MipLevels=mips; d.Texture1DArray.ArraySize=layers; }
                    else if(layers==1) { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2D; d.Texture2D.MipLevels=mips; }
                    else { d.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2DARRAY; d.Texture2DArray.MipLevels=mips; d.Texture2DArray.ArraySize=layers; }
                    g.device->CreateShaderResourceView(item.gpu.Get(),&d,handle);
                }
            } else if(uav) {
                D3D12_UNORDERED_ACCESS_VIEW_DESC d{}; d.ViewDimension=D3D12_UAV_DIMENSION_BUFFER; d.Buffer.NumElements=UINT(item.bytes.size()/layout::stride(r));
                if(type=="byte_address_buffer") { d.Format=DXGI_FORMAT_R32_TYPELESS; d.Buffer.Flags=D3D12_BUFFER_UAV_FLAG_RAW; d.Buffer.NumElements=UINT(item.bytes.size()/4); }
                else if(type=="typed_buffer") d.Format=dxgi_format(layout::format(r));
                else d.Buffer.StructureByteStride=layout::stride(r);
                g.device->CreateUnorderedAccessView(item.gpu.Get(),nullptr,&d,handle);
            } else {
                D3D12_SHADER_RESOURCE_VIEW_DESC d{}; d.ViewDimension=D3D12_SRV_DIMENSION_BUFFER; d.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING; d.Buffer.NumElements=UINT(item.bytes.size()/layout::stride(r));
                if(type=="byte_address_buffer") { d.Format=DXGI_FORMAT_R32_TYPELESS; d.Buffer.Flags=D3D12_BUFFER_SRV_FLAG_RAW; d.Buffer.NumElements=UINT(item.bytes.size()/4); }
                else if(type=="typed_buffer") d.Format=dxgi_format(layout::format(r));
                else d.Buffer.StructureByteStride=layout::stride(r);
                g.device->CreateShaderResourceView(item.gpu.Get(),&d,handle);
            }
            resources.push_back(std::move(item));
        }
    }
    void copy(Resource& r,bool download) {
        if(!r.texture) { g.list->CopyBufferRegion(download?r.readback.Get():r.gpu.Get(),0,download?r.gpu.Get():r.upload.Get(),0,r.copy_bytes); return; }
        for(UINT i=0;i<r.footprints.size();++i) {
            D3D12_TEXTURE_COPY_LOCATION image{},buffer{}; image.pResource=r.gpu.Get(); image.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX; image.SubresourceIndex=i;
            buffer.pResource=download?r.readback.Get():r.upload.Get(); buffer.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; buffer.PlacedFootprint=r.footprints[i];
            g.list->CopyTextureRegion(download?&buffer:&image,0,0,0,download?&image:&buffer,nullptr);
        }
    }
    void reset_outputs() {
        for(auto& r:resources) if(r.readback) { g.transition(r.gpu.Get(),r.state,D3D12_RESOURCE_STATE_COPY_DEST); copy(r,false); g.transition(r.gpu.Get(),D3D12_RESOURCE_STATE_COPY_DEST,r.state); }
    }
    void bind(bool graphics=false) {
        ID3D12DescriptorHeap* heaps[2]; UINT n=0; if(heap) heaps[n++]=heap.Get(); if(sampler_heap) heaps[n++]=sampler_heap.Get(); if(n) g.list->SetDescriptorHeaps(n,heaps);
        if(graphics) {
            g.list->SetGraphicsRootSignature(root.Get()); if(heap) g.list->SetGraphicsRootDescriptorTable(data_parameter,heap->GetGPUDescriptorHandleForHeapStart());
            if(sampler_heap) g.list->SetGraphicsRootDescriptorTable(sampler_parameter,sampler_heap->GetGPUDescriptorHandleForHeapStart());
            if(!constants.empty()) g.list->SetGraphicsRoot32BitConstants(constants_parameter,UINT(constants.size()),constants.data(),0);
        } else {
            g.list->SetComputeRootSignature(root.Get()); if(heap) g.list->SetComputeRootDescriptorTable(data_parameter,heap->GetGPUDescriptorHandleForHeapStart());
            if(sampler_heap) g.list->SetComputeRootDescriptorTable(sampler_parameter,sampler_heap->GetGPUDescriptorHandleForHeapStart());
            if(!constants.empty()) g.list->SetComputeRoot32BitConstants(constants_parameter,UINT(constants.size()),constants.data(),0);
        }
    }
    json download() {
        auto start=Clock::now(); g.reset();
        for(auto& r:resources) if(r.readback) { g.transition(r.gpu.Get(),r.state,D3D12_RESOURCE_STATE_COPY_SOURCE); copy(r,true); }
        g.submit(); json outputs=json::object();
        for(auto& r:resources) if(r.readback) {
            void* mapped=nullptr; D3D12_RANGE range{0,SIZE_T(r.copy_bytes)}; check(r.readback->Map(0,&range,&mapped),"Map resource readback");
            std::vector<char> packed(r.bytes.size());
            if(r.texture) for(size_t i=0;i<r.footprints.size();++i) {
                auto& f=r.footprints[i]; auto& sub=r.config.at("subresources")[i]; auto e=sub.at("extent").get<std::vector<UINT>>();
                UINT64 row=UINT64(e[0])*layout::format_bytes(r.config.at("format")); UINT64 offset=sub.at("offset");
                for(UINT z=0;z<e[2];++z) for(UINT y=0;y<e[1];++y)
                    std::memcpy(packed.data()+offset+(UINT64(z)*e[1]+y)*row,static_cast<char*>(mapped)+f.Offset+(UINT64(z)*e[1]+y)*f.Footprint.RowPitch,size_t(row));
            } else std::memcpy(packed.data(),mapped,packed.size());
            r.readback->Unmap(0,&emptyRange); std::ofstream f(path(r.config.at("output")),std::ios::binary); f.write(packed.data(),packed.size()); if(!f) throw std::runtime_error("Cannot write resource readback");
            outputs[r.config.at("name").get<std::string>()]=r.config.at("output");
        }
        return {{"outputs",outputs},{"readback_wall_ms",ms(start)}};
    }
};
