#pragma once
#include "vulkan_ray.hpp"
static VkFormat vk_format(const std::string& name) {
#define VK_FORMAT_NAME(key,dx,vk,dtype,channels,bytes) if(name==#key) return VK_FORMAT_##vk;
    CYSF_FORMATS(VK_FORMAT_NAME)
#undef VK_FORMAT_NAME
    throw std::runtime_error("Unsupported Vulkan format: "+name);
}
struct Resource {
    json config; std::vector<char> initial; Buffer* gpu=nullptr; Buffer* upload=nullptr; Buffer* readback=nullptr;
    Image* image=nullptr; VkBufferView view{}; VkSampler sampler{}; VkDescriptorType descriptor{};
    VkAccelerationStructureKHR acceleration{}; json acceleration_info;
};
struct VulkanResources {
    Session& s; std::vector<Resource> resources; std::vector<VkDescriptorSet> sets;
    Buffer* constants=nullptr; double upload_ms=0;
    VkShaderStageFlags shader_stages=VK_SHADER_STAGE_COMPUTE_BIT;
    explicit VulkanResources(Session& session,const json& p,VkShaderStageFlags stages=VK_SHADER_STAGE_COMPUTE_BIT):s(session),shader_stages(stages) {
        if(p.at("constants").size()>32||p.at("resources").size()>64) throw std::runtime_error("At most 32 DWORD constants and 64 resource descriptors");
        auto start=Clock::now(); auto& limits=s.physical.properties.limits;
        uint32_t max_set=0; for(auto& r:p.at("resources")) max_set=std::max(max_set,r.value("space",0u));
        if(max_set>=limits.maxBoundDescriptorSets) throw std::runtime_error("Register spaces exceed Vulkan maxBoundDescriptorSets");
        std::vector<std::vector<VkDescriptorSetLayoutBinding>> layouts(max_set+1); std::map<VkDescriptorType,uint32_t> counts;
        for(auto& r:p.at("resources")) {
            Resource v; v.config=r; auto type=layout::type(r); bool uav=r.at("kind")=="uav";
            v.descriptor=type=="sampler"?VK_DESCRIPTOR_TYPE_SAMPLER:type=="texture"?(uav?VK_DESCRIPTOR_TYPE_STORAGE_IMAGE:VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE):type=="constant_buffer"?VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER:type=="typed_buffer"?(uav?VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER:VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER):VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
            if(type=="acceleration_structure") v.descriptor=VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR;
            bool input=type=="vertex_buffer"||type=="index_buffer";
            if(!input&&!layout::array_index(r)) { layouts[r.value("space",0u)].push_back({layout::binding(r),v.descriptor,layout::array_size(r),stages,nullptr}); counts[v.descriptor]+=layout::array_size(r); }
            if(type=="sampler") {
                VkSamplerCreateInfo ci{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO}; bool linear=r.value("filter","point")=="linear";
                ci.magFilter=ci.minFilter=linear?VK_FILTER_LINEAR:VK_FILTER_NEAREST; ci.mipmapMode=linear?VK_SAMPLER_MIPMAP_MODE_LINEAR:VK_SAMPLER_MIPMAP_MODE_NEAREST;
                auto address=r.value("address","clamp"); ci.addressModeU=ci.addressModeV=ci.addressModeW=address=="repeat"?VK_SAMPLER_ADDRESS_MODE_REPEAT:address=="mirror"?VK_SAMPLER_ADDRESS_MODE_MIRRORED_REPEAT:VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE;
                ci.minLod=r.value("min_lod",0.f); ci.maxLod=r.value("max_lod",16.f); ci.maxAnisotropy=1;
                VkSampler sampler{}; check(vkCreateSampler(s.device,&ci,nullptr,&sampler),"Create sampler"); s.samplers.push_back(sampler); v.sampler=sampler; resources.push_back(std::move(v)); continue;
            }
            v.initial=read(path(r.at("input"))); if(v.initial.empty()||v.initial.size()>512ull*1024*1024) throw std::runtime_error("Invalid resource byte size");
            if(type=="acceleration_structure") { v.acceleration=build_ray_scene(s,r,v.initial,v.acceleration_info); resources.push_back(std::move(v)); continue; }
            if(type=="texture") {
                if(uav&&r.value("mip_levels",1u)!=1) throw std::runtime_error("Writable texture views currently require one mip");
                auto e=r.at("extent").get<std::vector<uint32_t>>(); if(e.size()!=3) throw std::runtime_error("Texture needs 3D extent");
                auto dim=r.at("dimension").get<std::string>(); auto format=vk_format(r.at("format")); VkFormatProperties props{}; vkGetPhysicalDeviceFormatProperties(s.physical.handle,format,&props);
                VkFormatFeatureFlags needed=(uav?VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT:VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT)|VK_FORMAT_FEATURE_TRANSFER_SRC_BIT|VK_FORMAT_FEATURE_TRANSFER_DST_BIT;
                if((props.optimalTilingFeatures&needed)!=needed) throw std::runtime_error("Texture format usage unsupported on Vulkan device");
                VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO}; ci.imageType=dim=="1d"?VK_IMAGE_TYPE_1D:dim=="3d"?VK_IMAGE_TYPE_3D:VK_IMAGE_TYPE_2D;
                ci.format=format; ci.extent={e[0],e[1],e[2]}; ci.mipLevels=r.value("mip_levels",1u); ci.arrayLayers=r.value("layers",1u); ci.samples=VK_SAMPLE_COUNT_1_BIT; ci.tiling=VK_IMAGE_TILING_OPTIMAL;
                ci.usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT|(uav?VK_IMAGE_USAGE_STORAGE_BIT:VK_IMAGE_USAGE_SAMPLED_BIT); if(dim=="cube") ci.flags=VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT;
                VkImageFormatProperties image_props{}; check(vkGetPhysicalDeviceImageFormatProperties(s.physical.handle,format,ci.imageType,ci.tiling,ci.usage,ci.flags,&image_props),"Query image format limits");
                if(e[0]>image_props.maxExtent.width||e[1]>image_props.maxExtent.height||e[2]>image_props.maxExtent.depth||ci.arrayLayers>image_props.maxArrayLayers||ci.mipLevels>image_props.maxMipLevels) throw std::runtime_error("Texture dimensions exceed device format limits");
                s.images.emplace_back(); v.image=&s.images.back(); check(vkCreateImage(s.device,&ci,nullptr,&v.image->handle),"Create image");
                VkMemoryRequirements mr{}; vkGetImageMemoryRequirements(s.device,v.image->handle,&mr); uint32_t chosen=UINT32_MAX;
                for(uint32_t i=0;i<s.physical.memory.memoryTypeCount;++i) if(mr.memoryTypeBits&(1u<<i)) { if(chosen==UINT32_MAX) chosen=i; if(s.physical.memory.memoryTypes[i].propertyFlags&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT) { chosen=i; break; } }
                if(chosen==UINT32_MAX) throw std::runtime_error("No image memory type"); VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize=mr.size; ai.memoryTypeIndex=chosen;
                check(vkAllocateMemory(s.device,&ai,nullptr,&v.image->memory),"Allocate image memory"); check(vkBindImageMemory(s.device,v.image->handle,v.image->memory,0),"Bind image memory");
                VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO}; vi.image=v.image->handle; vi.format=format;
                vi.viewType=dim=="3d"?VK_IMAGE_VIEW_TYPE_3D:dim=="cube"?(ci.arrayLayers>6?VK_IMAGE_VIEW_TYPE_CUBE_ARRAY:VK_IMAGE_VIEW_TYPE_CUBE):dim=="1d"?(ci.arrayLayers>1?VK_IMAGE_VIEW_TYPE_1D_ARRAY:VK_IMAGE_VIEW_TYPE_1D):(ci.arrayLayers>1?VK_IMAGE_VIEW_TYPE_2D_ARRAY:VK_IMAGE_VIEW_TYPE_2D);
                vi.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,ci.mipLevels,0,ci.arrayLayers}; check(vkCreateImageView(s.device,&vi,nullptr,&v.image->view),"Create image view");
            } else {
                VkBufferUsageFlags usage=VK_BUFFER_USAGE_TRANSFER_SRC_BIT|VK_BUFFER_USAGE_TRANSFER_DST_BIT;
                if(type=="vertex_buffer") usage|=VK_BUFFER_USAGE_VERTEX_BUFFER_BIT;
                else if(type=="index_buffer") usage|=VK_BUFFER_USAGE_INDEX_BUFFER_BIT;
                else if(type=="constant_buffer") { if(v.initial.size()>limits.maxUniformBufferRange) throw std::runtime_error("Constant buffer too large"); usage|=VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT; }
                else if(type=="typed_buffer") usage|=uav?VK_BUFFER_USAGE_STORAGE_TEXEL_BUFFER_BIT:VK_BUFFER_USAGE_UNIFORM_TEXEL_BUFFER_BIT;
                else { if(v.initial.size()>limits.maxStorageBufferRange) throw std::runtime_error("Storage buffer too large"); usage|=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT; }
                v.gpu=&s.buffer(v.initial.size(),usage,0,VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
                if(type=="typed_buffer") {
                    VkBufferViewCreateInfo vi{VK_STRUCTURE_TYPE_BUFFER_VIEW_CREATE_INFO}; vi.buffer=v.gpu->handle; vi.format=vk_format(layout::format(r)); vi.range=v.gpu->size;
                    VkFormatProperties props{}; vkGetPhysicalDeviceFormatProperties(s.physical.handle,vi.format,&props); auto flag=uav?VK_FORMAT_FEATURE_STORAGE_TEXEL_BUFFER_BIT:VK_FORMAT_FEATURE_UNIFORM_TEXEL_BUFFER_BIT;
                    if(!(props.bufferFeatures&flag)||v.initial.size()/layout::stride(r)>limits.maxTexelBufferElements) throw std::runtime_error("Typed buffer format/size unsupported");
                    check(vkCreateBufferView(s.device,&vi,nullptr,&v.view),"Create typed buffer view"); s.buffer_views.push_back(v.view);
                }
            }
            v.upload=&s.buffer(v.initial.size(),VK_BUFFER_USAGE_TRANSFER_SRC_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT); s.write(*v.upload,v.initial.data(),v.initial.size());
            if(uav) v.readback=&s.buffer(v.initial.size(),VK_BUFFER_USAGE_TRANSFER_DST_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_CACHED_BIT);
            resources.push_back(std::move(v));
        }
        if(!p.at("constants").empty()) {
            auto values=p.at("constants").get<std::vector<uint32_t>>(); constants=&s.buffer(values.size()*4,VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT); s.write(*constants,values.data(),values.size()*4);
            layouts[0].push_back({64,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1,stages,nullptr}); ++counts[VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER];
        }
        if(counts[VK_DESCRIPTOR_TYPE_STORAGE_BUFFER]>limits.maxPerStageDescriptorStorageBuffers||counts[VK_DESCRIPTOR_TYPE_STORAGE_BUFFER]>limits.maxDescriptorSetStorageBuffers||
           counts[VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER]>limits.maxPerStageDescriptorUniformBuffers||counts[VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER]>limits.maxDescriptorSetUniformBuffers||
           counts[VK_DESCRIPTOR_TYPE_SAMPLER]>limits.maxPerStageDescriptorSamplers||counts[VK_DESCRIPTOR_TYPE_SAMPLER]>limits.maxDescriptorSetSamplers||
           counts[VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE]+counts[VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER]>limits.maxPerStageDescriptorSampledImages||
           counts[VK_DESCRIPTOR_TYPE_STORAGE_IMAGE]+counts[VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER]>limits.maxPerStageDescriptorStorageImages) throw std::runtime_error("Resource descriptor counts exceed Vulkan device limits");
        if(counts[VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR]>s.physical.acceleration_props.maxPerStageDescriptorAccelerationStructures||
           counts[VK_DESCRIPTOR_TYPE_ACCELERATION_STRUCTURE_KHR]>s.physical.acceleration_props.maxDescriptorSetAccelerationStructures) throw std::runtime_error("Acceleration descriptor counts exceed Vulkan device limits");
        for(auto& bindings:layouts) {
            VkDescriptorSetLayoutCreateInfo ci{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO}; ci.bindingCount=uint32_t(bindings.size()); ci.pBindings=bindings.data(); VkDescriptorSetLayout layout{};
            check(vkCreateDescriptorSetLayout(s.device,&ci,nullptr,&layout),"Create resource set layout"); s.set_layouts.push_back(layout);
        }
        std::vector<VkDescriptorPoolSize> sizes; for(auto [type,n]:counts) if(n) sizes.push_back({type,n});
        VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO}; pi.maxSets=uint32_t(layouts.size()); pi.poolSizeCount=uint32_t(sizes.size()); pi.pPoolSizes=sizes.data();
        check(vkCreateDescriptorPool(s.device,&pi,nullptr,&s.descriptor_pool),"Create resource descriptor pool");
        VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO}; ai.descriptorPool=s.descriptor_pool; ai.descriptorSetCount=uint32_t(s.set_layouts.size()); ai.pSetLayouts=s.set_layouts.data();
        sets.resize(layouts.size()); check(vkAllocateDescriptorSets(s.device,&ai,sets.data()),"Allocate resource sets");
        for(auto& r:resources) {
            if(layout::type(r.config)=="vertex_buffer"||layout::type(r.config)=="index_buffer") continue;
            VkDescriptorBufferInfo buffer{}; VkDescriptorImageInfo image{}; VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; w.dstSet=sets[r.config.value("space",0u)]; w.dstBinding=layout::binding(r.config); w.dstArrayElement=layout::array_index(r.config); w.descriptorCount=1; w.descriptorType=r.descriptor;
            VkWriteDescriptorSetAccelerationStructureKHR acceleration{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET_ACCELERATION_STRUCTURE_KHR}; acceleration.accelerationStructureCount=1; acceleration.pAccelerationStructures=&r.acceleration;
            if(r.acceleration) w.pNext=&acceleration;
            else if(r.image||r.sampler) { image.sampler=r.sampler; image.imageView=r.image?r.image->view:VK_NULL_HANDLE; image.imageLayout=VK_IMAGE_LAYOUT_GENERAL; w.pImageInfo=&image; }
            else if(r.view) w.pTexelBufferView=&r.view;
            else { buffer={r.gpu->handle,0,r.gpu->size}; w.pBufferInfo=&buffer; }
            vkUpdateDescriptorSets(s.device,1,&w,0,nullptr);
        }
        if(constants) {
            VkDescriptorBufferInfo buffer{constants->handle,0,constants->size}; VkWriteDescriptorSet w{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}; w.dstSet=sets[0]; w.dstBinding=64; w.descriptorCount=1; w.descriptorType=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER; w.pBufferInfo=&buffer; vkUpdateDescriptorSets(s.device,1,&w,0,nullptr);
        }
        s.begin(); for(auto& r:resources) if(r.upload) upload(r,true); s.submit(); upload_ms=ms(start);
        VkPipelineLayoutCreateInfo pli{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO}; pli.setLayoutCount=uint32_t(s.set_layouts.size()); pli.pSetLayouts=s.set_layouts.data();
        check(vkCreatePipelineLayout(s.device,&pli,nullptr,&s.pipeline_layout),"Create resource pipeline layout");
    }
    VkPipelineStageFlags stages() const { return (shader_stages&VK_SHADER_STAGE_RAYGEN_BIT_KHR)?VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR:shader_stages==VK_SHADER_STAGE_COMPUTE_BIT?VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT:VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT; }
    void image_barrier(Resource& r,VkImageLayout old_layout,VkImageLayout new_layout,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkAccessFlags src_access,VkAccessFlags dst_access) {
        VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER}; b.oldLayout=old_layout; b.newLayout=new_layout; b.srcAccessMask=src_access; b.dstAccessMask=dst_access;
        b.srcQueueFamilyIndex=b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED; b.image=r.image->handle; b.subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,r.config.value("mip_levels",1u),0,r.config.value("layers",1u)};
        vkCmdPipelineBarrier(s.command,src,dst,0,0,nullptr,0,nullptr,1,&b);
    }
    void copy_image(Resource& r,bool download) {
        std::vector<VkBufferImageCopy> copies;
        for(auto& sub:r.config.at("subresources")) {
            auto e=sub.at("extent").get<std::vector<uint32_t>>(); VkBufferImageCopy copy{}; copy.bufferOffset=sub.at("offset"); copy.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,sub.at("mip").get<uint32_t>(),sub.at("layer").get<uint32_t>(),1}; copy.imageExtent={e[0],e[1],e[2]}; copies.push_back(copy);
        }
        if(download) vkCmdCopyImageToBuffer(s.command,r.image->handle,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,r.readback->handle,uint32_t(copies.size()),copies.data());
        else vkCmdCopyBufferToImage(s.command,r.upload->handle,r.image->handle,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,uint32_t(copies.size()),copies.data());
    }
    void upload(Resource& r,bool initial) {
        auto access=r.readback?(VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT):layout::type(r.config)=="constant_buffer"?VK_ACCESS_UNIFORM_READ_BIT:VK_ACCESS_SHADER_READ_BIT;
        if(layout::type(r.config)=="vertex_buffer") access=VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT;
        if(layout::type(r.config)=="index_buffer") access=VK_ACCESS_INDEX_READ_BIT;
        auto destination=stages();
        // Index fixtures may feed AS construction without an input-assembly stage.
        if(layout::type(r.config)=="index_buffer"||layout::type(r.config)=="vertex_buffer") { destination=VK_PIPELINE_STAGE_ALL_COMMANDS_BIT; access=VK_ACCESS_MEMORY_READ_BIT; }
        if(r.image) {
            image_barrier(r,initial?VK_IMAGE_LAYOUT_UNDEFINED:VK_IMAGE_LAYOUT_GENERAL,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,initial?VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT:VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,initial?0:VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT,VK_ACCESS_TRANSFER_WRITE_BIT);
            copy_image(r,false); image_barrier(r,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,VK_IMAGE_LAYOUT_GENERAL,VK_PIPELINE_STAGE_TRANSFER_BIT,destination,VK_ACCESS_TRANSFER_WRITE_BIT,access);
        } else {
            if(!initial) s.barrier(r.gpu->handle,VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT,VK_ACCESS_TRANSFER_WRITE_BIT);
            VkBufferCopy copy{0,0,r.gpu->size}; vkCmdCopyBuffer(s.command,r.upload->handle,r.gpu->handle,1,&copy); s.barrier(r.gpu->handle,VK_PIPELINE_STAGE_TRANSFER_BIT,destination,VK_ACCESS_TRANSFER_WRITE_BIT,access);
        }
    }
    void reset_outputs() { for(auto& r:resources) if(r.readback) upload(r,false); }
    void bind(VkPipelineBindPoint point=VK_PIPELINE_BIND_POINT_COMPUTE) { vkCmdBindDescriptorSets(s.command,point,s.pipeline_layout,0,uint32_t(sets.size()),sets.data(),0,nullptr); }
    json download() {
        auto start=Clock::now(); s.begin();
        for(auto& r:resources) if(r.readback) {
            if(r.image) { image_barrier(r,VK_IMAGE_LAYOUT_GENERAL,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,stages(),VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT); copy_image(r,true); }
            else { s.barrier(r.gpu->handle,stages(),VK_PIPELINE_STAGE_TRANSFER_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_TRANSFER_READ_BIT); VkBufferCopy copy{0,0,r.gpu->size}; vkCmdCopyBuffer(s.command,r.gpu->handle,r.readback->handle,1,&copy); }
            s.barrier(r.readback->handle,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,VK_ACCESS_TRANSFER_WRITE_BIT,VK_ACCESS_HOST_READ_BIT);
        }
        s.submit(); json outputs=json::object(),memory=json::array();
        for(auto& r:resources) if(r.readback) {
            void* data=nullptr; check(vkMapMemory(s.device,r.readback->memory,0,VK_WHOLE_SIZE,0,&data),"Map resource readback");
            if(!(r.readback->flags&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) { VkMappedMemoryRange range{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE}; range.memory=r.readback->memory; range.size=VK_WHOLE_SIZE; check(vkInvalidateMappedMemoryRanges(s.device,1,&range),"Invalidate resource readback"); }
            std::ofstream f(path(r.config.at("output")),std::ios::binary); f.write(static_cast<const char*>(data),r.initial.size()); vkUnmapMemory(s.device,r.readback->memory); if(!f) throw std::runtime_error("Cannot write resource readback"); outputs[r.config.at("name").get<std::string>()]=r.config.at("output");
            memory.push_back({{"name",r.config.at("name")},{"category",layout::type(r.config)},{"upload_memory_flags",r.upload->flags},{"readback_memory_flags",r.readback->flags}});
        }
        return {{"outputs",outputs},{"memory_allocations",memory},{"readback_wall_ms",ms(start)}};
    }
};
