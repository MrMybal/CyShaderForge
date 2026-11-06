#pragma once
struct D3DRayScene {
    ComPtr<ID3D12Resource> vertices,indices,instances,blas,tlas,scratch; json info;
    D3DRayScene(Gpu& g,const json& r,const std::vector<char>& bytes) {
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{}; check(g.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options)),"Query ray tracing tier");
        if(options.RaytracingTier<D3D12_RAYTRACING_TIER_1_0) throw std::runtime_error("Acceleration structures require DXR tier 1.0 on the selected GPU");
        bool procedural=r.value("geometry","triangles")=="aabbs"; auto divisor=procedural?2u:3u;
        bool indexed=r.contains("index_input"); auto index_count=r.value("index_count",0u);
        auto count=r.at("count").get<UINT>(); if(!count||(!indexed&&count%divisor)||bytes.size()!=size_t(count)*12) throw std::runtime_error("Ray geometry requires triangle triples or min/max AABB pairs of float3 records");
        ComPtr<ID3D12Device5> device; check(g.device.As(&device),"Query ray tracing device"); ComPtr<ID3D12GraphicsCommandList4> list; check(g.list.As(&list),"Query ray tracing command list");
        auto upload=[&](const void* data,size_t size) { auto buffer=g.buffer(size,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ); void* mapped=nullptr; check(buffer->Map(0,&emptyRange,&mapped),"Map ray geometry"); std::memcpy(mapped,data,size); buffer->Unmap(0,nullptr); return buffer; };
        vertices=upload(bytes.data(),bytes.size());
        D3D12_RAYTRACING_GEOMETRY_DESC geometry{}; geometry.Type=procedural?D3D12_RAYTRACING_GEOMETRY_TYPE_PROCEDURAL_PRIMITIVE_AABBS:D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
        geometry.Flags=r.value("opaque",true)?D3D12_RAYTRACING_GEOMETRY_FLAG_OPAQUE:D3D12_RAYTRACING_GEOMETRY_FLAG_NONE;
        if(procedural) { geometry.AABBs.AABBCount=count/2; geometry.AABBs.AABBs={vertices->GetGPUVirtualAddress(),24}; }
        else { geometry.Triangles.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT; geometry.Triangles.VertexCount=count; geometry.Triangles.VertexBuffer={vertices->GetGPUVirtualAddress(),12}; geometry.Triangles.IndexFormat=DXGI_FORMAT_UNKNOWN; }
        if(indexed) {
            auto data=read(path(r.at("index_input"))); auto size=r.at("index_dtype")=="uint16"?2u:4u;
            if(procedural||!index_count||index_count%3||data.size()!=size_t(index_count)*size) throw std::runtime_error("Invalid indexed triangle geometry");
            for(size_t i=0;i<index_count;++i) { UINT index=0; std::memcpy(&index,data.data()+i*size,size); if(index>=count) throw std::runtime_error("Triangle index outside vertex buffer"); }
            indices=upload(data.data(),data.size()); geometry.Triangles.IndexCount=index_count; geometry.Triangles.IndexFormat=size==2?DXGI_FORMAT_R16_UINT:DXGI_FORMAT_R32_UINT; geometry.Triangles.IndexBuffer=indices->GetGPUVirtualAddress();
        }
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS bottom{}; bottom.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
        bottom.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE; bottom.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; bottom.NumDescs=1; bottom.pGeometryDescs=&geometry;
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO bi{}; device->GetRaytracingAccelerationStructurePrebuildInfo(&bottom,&bi);
        auto instance_config=r.at("instances"); std::vector<D3D12_RAYTRACING_INSTANCE_DESC> descriptors(instance_config.size());
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS top{}; top.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        top.Flags=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE; top.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY; top.NumDescs=UINT(descriptors.size());
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO ti{}; device->GetRaytracingAccelerationStructurePrebuildInfo(&top,&ti);
        auto scratch_size=std::max(bi.ScratchDataSizeInBytes,ti.ScratchDataSizeInBytes);
        if(!bi.ResultDataMaxSizeInBytes||!ti.ResultDataMaxSizeInBytes||bi.ResultDataMaxSizeInBytes+ti.ResultDataMaxSizeInBytes+scratch_size>512ull*1024*1024) throw std::runtime_error("Ray acceleration allocation exceeds 512 MiB budget");
        blas=g.buffer(bi.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,true);
        tlas=g.buffer(ti.ResultDataMaxSizeInBytes,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE,true);
        scratch=g.buffer(scratch_size,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,true);
        for(size_t i=0;i<descriptors.size();++i) {
            auto& d=descriptors[i]; auto values=instance_config[i].at("transform").get<std::vector<float>>(); if(values.size()!=12) throw std::runtime_error("Ray instance requires a 3x4 transform");
            std::memcpy(d.Transform,values.data(),48); d.InstanceID=instance_config[i].value("id",0u); d.InstanceMask=instance_config[i].value("mask",255u); d.InstanceContributionToHitGroupIndex=instance_config[i].value("sbt_offset",0u);
            d.Flags=D3D12_RAYTRACING_INSTANCE_FLAG_TRIANGLE_CULL_DISABLE; d.AccelerationStructure=blas->GetGPUVirtualAddress();
        }
        instances=upload(descriptors.data(),descriptors.size()*sizeof(descriptors[0])); top.InstanceDescs=instances->GetGPUVirtualAddress();
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC build{}; build.Inputs=bottom; build.DestAccelerationStructureData=blas->GetGPUVirtualAddress(); build.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
        list->BuildRaytracingAccelerationStructure(&build,0,nullptr);
        D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; g.list->ResourceBarrier(1,&barrier);
        build.Inputs=top; build.DestAccelerationStructureData=tlas->GetGPUVirtualAddress(); list->BuildRaytracingAccelerationStructure(&build,0,nullptr); g.list->ResourceBarrier(1,&barrier);
        info={{"name",r.at("name")},{"geometry",procedural?"aabbs":"triangles"},{"opaque",r.value("opaque",true)},{"indexed",indexed},{"index_dtype",indexed?r.at("index_dtype"):json(nullptr)},{"index_count",index_count},{"triangles",procedural?0:(indexed?index_count:count)/3},{"aabbs",procedural?count/2:0},{"instances",descriptors.size()},{"blas_bytes",bi.ResultDataMaxSizeInBytes},{"tlas_bytes",ti.ResultDataMaxSizeInBytes},{"scratch_bytes",scratch_size},
            {"build_policy","static geometry; prefer fast trace; build in upload submission, excluded from shader timing"}};
    }
};
