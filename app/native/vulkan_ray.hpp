#pragma once
static VkDeviceAddress buffer_address(Session& s,Buffer& buffer) {
    VkBufferDeviceAddressInfo info{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO}; info.buffer=buffer.handle;
    auto address=vkGetBufferDeviceAddress(s.device,&info); if(!address) throw std::runtime_error("Ray buffer has no device address"); return address;
}
static VkAccelerationStructureKHR build_ray_scene(Session& s,const json& r,const std::vector<char>& bytes,json& metadata) {
    if(!s.physical.info.at("ray_tracing").at("acceleration_structures").get<bool>()) throw std::runtime_error("Selected Vulkan GPU does not expose acceleration structures");
    auto start=Clock::now(); auto count=r.at("count").get<uint32_t>(); auto configs=r.at("instances");
    auto& props=s.physical.acceleration_props;
    bool procedural=r.value("geometry","")=="aabbs"; uint32_t divisor=procedural?2:3;
    bool indexed=r.contains("index_input"); auto index_count=r.value("index_count",0u);
    if(!count||(!indexed&&count%divisor)||bytes.size()!=size_t(count)*12||(indexed?index_count/3:count/divisor)>props.maxPrimitiveCount||configs.size()>props.maxInstanceCount) throw std::runtime_error("Ray triangle/instance count exceeds contract/device limits");
    auto& vertices=s.buffer(bytes.size(),VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT); s.write(vertices,bytes.data(),bytes.size());
    VkAccelerationStructureGeometryKHR bottom{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR}; bottom.flags=r.value("opaque",true)?VK_GEOMETRY_OPAQUE_BIT_KHR:0;
    if(procedural) {
        bottom.geometryType=VK_GEOMETRY_TYPE_AABBS_KHR; bottom.geometry.aabbs={VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_AABBS_DATA_KHR};
        bottom.geometry.aabbs.data.deviceAddress=buffer_address(s,vertices); bottom.geometry.aabbs.stride=24;
    } else {
        bottom.geometryType=VK_GEOMETRY_TYPE_TRIANGLES_KHR;
        auto& triangles=bottom.geometry.triangles; triangles={VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR}; triangles.vertexFormat=VK_FORMAT_R32G32B32_SFLOAT;
        triangles.vertexData.deviceAddress=buffer_address(s,vertices); triangles.vertexStride=12; triangles.maxVertex=count-1; triangles.indexType=VK_INDEX_TYPE_NONE_KHR;
        VkFormatProperties format{}; vkGetPhysicalDeviceFormatProperties(s.physical.handle,triangles.vertexFormat,&format);
        if(!(format.bufferFeatures&VK_FORMAT_FEATURE_ACCELERATION_STRUCTURE_VERTEX_BUFFER_BIT_KHR)) throw std::runtime_error("Ray float3 vertex format unsupported");
    }
    if(indexed) {
        auto data=read(path(r.at("index_input"))); auto size=r.at("index_dtype")=="uint16"?2u:4u;
        if(procedural||!index_count||index_count%3||data.size()!=size_t(index_count)*size) throw std::runtime_error("Invalid indexed triangle geometry");
        for(size_t i=0;i<index_count;++i) { uint32_t index=0; std::memcpy(&index,data.data()+i*size,size); if(index>=count) throw std::runtime_error("Triangle index outside vertex buffer"); }
        auto& indices=s.buffer(data.size(),VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT); s.write(indices,data.data(),data.size());
        bottom.geometry.triangles.indexType=size==2?VK_INDEX_TYPE_UINT16:VK_INDEX_TYPE_UINT32; bottom.geometry.triangles.indexData.deviceAddress=buffer_address(s,indices);
    }
    uint64_t total_bytes=0; json sizes=json::array();
    auto build=[&](VkAccelerationStructureTypeKHR type,VkAccelerationStructureGeometryKHR& geometry,uint32_t primitives) {
        VkAccelerationStructureBuildGeometryInfoKHR info{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR}; info.type=type;
        info.flags=VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR; info.mode=VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR; info.geometryCount=1; info.pGeometries=&geometry;
        VkAccelerationStructureBuildSizesInfoKHR size{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR}; vkGetAccelerationStructureBuildSizesKHR(s.device,VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR,&info,&primitives,&size);
        auto alignment=props.minAccelerationStructureScratchOffsetAlignment; if(!alignment) throw std::runtime_error("Invalid ray scratch alignment");
        total_bytes+=size.accelerationStructureSize+size.buildScratchSize+alignment;
        if(!size.accelerationStructureSize||total_bytes>512ull*1024*1024) throw std::runtime_error("Ray acceleration allocation exceeds 512 MiB budget");
        auto& storage=s.buffer(size.accelerationStructureSize,VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        auto& scratch=s.buffer(std::max(size.buildScratchSize,VkDeviceSize(1))+alignment,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR}; ci.buffer=storage.handle; ci.size=size.accelerationStructureSize; ci.type=type; VkAccelerationStructureKHR acceleration{};
        check(vkCreateAccelerationStructureKHR(s.device,&ci,nullptr,&acceleration),"Create acceleration structure"); s.acceleration_structures.push_back(acceleration);
        info.dstAccelerationStructure=acceleration; auto address=buffer_address(s,scratch); info.scratchData.deviceAddress=(address+alignment-1)/alignment*alignment;
        VkAccelerationStructureBuildRangeInfoKHR range{}; range.primitiveCount=primitives; const auto* ranges=&range;
        s.begin(); vkCmdBuildAccelerationStructuresKHR(s.command,1,&info,&ranges);
        VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; barrier.srcAccessMask=VK_ACCESS_ACCELERATION_STRUCTURE_WRITE_BIT_KHR; barrier.dstAccessMask=VK_ACCESS_ACCELERATION_STRUCTURE_READ_BIT_KHR;
        vkCmdPipelineBarrier(s.command,VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR,VK_PIPELINE_STAGE_ACCELERATION_STRUCTURE_BUILD_BIT_KHR|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT|(s.physical.info.at("ray_tracing").at("ray_pipeline").get<bool>()?VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR:0)|VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT,0,1,&barrier,0,nullptr,0,nullptr); s.submit();
        sizes.push_back({{"type",type==VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR?"blas":"tlas"},{"bytes",size.accelerationStructureSize},{"scratch_bytes",size.buildScratchSize}}); return acceleration;
    };
    auto blas=build(VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR,bottom,indexed?index_count/3:count/divisor);
    VkAccelerationStructureDeviceAddressInfoKHR address_info{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR}; address_info.accelerationStructure=blas;
    auto blas_address=vkGetAccelerationStructureDeviceAddressKHR(s.device,&address_info); if(!blas_address) throw std::runtime_error("BLAS has no device address");
    std::vector<VkAccelerationStructureInstanceKHR> instances(configs.size());
    for(size_t i=0;i<instances.size();++i) {
        auto& d=instances[i]; auto values=configs[i].at("transform").get<std::vector<float>>(); if(values.size()!=12) throw std::runtime_error("Ray instance requires a 3x4 transform");
        std::memcpy(d.transform.matrix,values.data(),48); d.instanceCustomIndex=configs[i].value("id",0u); d.mask=configs[i].value("mask",255u); d.instanceShaderBindingTableRecordOffset=configs[i].value("sbt_offset",0u);
        d.flags=VK_GEOMETRY_INSTANCE_TRIANGLE_FACING_CULL_DISABLE_BIT_KHR; d.accelerationStructureReference=blas_address;
    }
    auto& instance_data=s.buffer(instances.size()*sizeof(instances[0]),VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT); s.write(instance_data,instances.data(),instances.size()*sizeof(instances[0]));
    VkAccelerationStructureGeometryKHR top{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR}; top.geometryType=VK_GEOMETRY_TYPE_INSTANCES_KHR;
    top.geometry.instances={VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR}; top.geometry.instances.data.deviceAddress=buffer_address(s,instance_data);
    auto tlas=build(VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR,top,uint32_t(instances.size()));
    metadata={{"name",r.at("name")},{"geometry",procedural?"aabbs":"triangles"},{"opaque",r.value("opaque",true)},{"indexed",indexed},{"index_dtype",indexed?r.at("index_dtype"):json(nullptr)},{"index_count",index_count},{"triangles",procedural?0:(indexed?index_count:count)/3},{"aabbs",procedural?count/2:0},{"instances",instances.size()},{"allocations",sizes},{"build_wall_ms",ms(start)},
        {"build_policy","static geometry; prefer fast trace; build completed before shader timing"}};
    return tlas;
}
