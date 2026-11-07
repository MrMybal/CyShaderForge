#pragma once
static json run_compute(const json& p) {
    if(p.value("operation","")=="reflect") { Reflection reflection(p); return {{"ok",true},{"reflection",reflection.info()}}; }
    Session s(p.value("debug",false)); s.open(p.value("adapter",size_t(0))); const auto& limits=s.physical.properties.limits;
    struct Pass { std::string name; std::array<uint32_t,3> threads{},groups{}; VkPipeline pipeline{}; json reflection; };
    auto requests=layout::compute_passes(p,"spirv"); std::vector<Pass> passes;
    // Reject impossible explicit dispatches before allocating or uploading any resource.
    for(const auto& q:requests) if(q.contains("groups")) {
        auto values=q.at("groups").get<std::vector<uint64_t>>();
        if(values.size()!=3) throw std::runtime_error("3D dispatch dimensions required");
        for(size_t i=0;i<3;++i) if(!values[i]||values[i]>limits.maxComputeWorkGroupCount[i]) throw std::runtime_error("Dispatch dimension out of range for this Vulkan device");
    }
    VulkanResources resources(s,p); double pipeline_ms=0;
    for(const auto& q:requests) {
        Reflection reflection(q); reflection.check_device(s.physical); Pass pass; pass.name=q.at("pass_name"); pass.threads=reflection.threads; pass.reflection=reflection.info();
        auto values=q.at(q.contains("groups")?"groups":"elements").get<std::vector<uint32_t>>();
        if(values.size()!=3) throw std::runtime_error("3D dispatch dimensions required");
        for(size_t i=0;i<3;++i) {
            auto count=q.contains("groups")?uint64_t(values[i]):(uint64_t(values[i])+pass.threads[i]-1)/pass.threads[i];
            if(!count||count>limits.maxComputeWorkGroupCount[i]) throw std::runtime_error("Dispatch dimension out of range for this Vulkan device"); pass.groups[i]=uint32_t(count);
        }
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO}; mi.codeSize=reflection.words.size()*4; mi.pCode=reflection.words.data(); VkShaderModule module{};
        check(vkCreateShaderModule(s.device,&mi,nullptr,&module),"Create compute pass module"); s.modules.push_back(module);
        auto pt=Clock::now(); std::string entry=q.at("entry"); VkComputePipelineCreateInfo pci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO}; pci.layout=s.pipeline_layout;
        pci.stage={VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO}; pci.stage.stage=VK_SHADER_STAGE_COMPUTE_BIT; pci.stage.module=module; pci.stage.pName=entry.c_str();
        check(vkCreateComputePipelines(s.device,VK_NULL_HANDLE,1,&pci,nullptr,&pass.pipeline),"Create compute pass pipeline"); s.pipelines.push_back(pass.pipeline); pipeline_ms+=ms(pt); passes.push_back(std::move(pass));
    }
    bool multi=passes.size()>1; uint32_t query_count=multi?2+2*uint32_t(passes.size()):2;
    VkQueryPoolCreateInfo qci{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO}; qci.queryType=VK_QUERY_TYPE_TIMESTAMP; qci.queryCount=query_count;
    check(vkCreateQueryPool(s.device,&qci,nullptr,&s.queries),"Create timestamp query pool");
    int warmup=p.value("warmup",8),repetitions=p.value("repetitions",31);
    if(warmup<0||warmup>1000||repetitions<1||repetitions>10000) throw std::runtime_error("Invalid sample counts");
    json samples=json::array(),pass_samples=json::object(),pass_groups=json::object(),pass_threads=json::object(),reflections=json::object(); double reset_wall_ms=0;
    for(auto& pass:passes) { pass_samples[pass.name]=json::array(); pass_groups[pass.name]=pass.groups; pass_threads[pass.name]=pass.threads; reflections[pass.name]=pass.reflection; }
    for(int sample=-warmup;sample<repetitions;++sample) {
        auto reset_time=Clock::now(); s.begin(); resources.reset_outputs(); vkCmdResetQueryPool(s.command,s.queries,0,query_count); s.submit(); reset_wall_ms+=ms(reset_time);
        s.begin(); resources.bind(); vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,s.queries,0);
        for(uint32_t i=0;i<passes.size();++i) {
            auto& pass=passes[i]; vkCmdBindPipeline(s.command,VK_PIPELINE_BIND_POINT_COMPUTE,pass.pipeline);
            if(multi) vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,s.queries,2+2*i);
            vkCmdDispatch(s.command,pass.groups[0],pass.groups[1],pass.groups[2]);
            VkMemoryBarrier completion{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; completion.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT; completion.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
            vkCmdPipelineBarrier(s.command,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,0,1,&completion,0,nullptr,0,nullptr);
            if(multi) vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,s.queries,3+2*i);
        }
        vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,s.queries,1); s.submit();
        std::vector<uint64_t> ticks(size_t(query_count)*2);
        check(vkGetQueryPoolResults(s.device,s.queries,0,query_count,ticks.size()*8,ticks.data(),16,VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WITH_AVAILABILITY_BIT),"Read timestamp queries");
        for(uint32_t i=0;i<query_count;++i) if(!ticks[i*2+1]) throw std::runtime_error("GPU timestamp unavailable after completed fence");
        auto duration=[&](uint32_t first,uint32_t last) { uint64_t delta=ticks[last*2]-ticks[first*2]; if(s.physical.valid_bits<64) delta&=(uint64_t(1)<<s.physical.valid_bits)-1; return double(delta)*limits.timestampPeriod/1000.0; };
        if(sample>=0) { samples.push_back(duration(0,1)); for(uint32_t i=0;i<passes.size();++i) pass_samples[passes[i].name].push_back(duration(multi?2+2*i:0,multi?3+2*i:1)); }
    }
    auto downloaded=resources.download(); auto selected=multi?p.at("pipeline").at("selected_pass").get<std::string>():passes[0].name;
    json scenes=json::array(); for(auto& r:resources.resources) if(r.acceleration) scenes.push_back(r.acceleration_info);
    return {{"ok",true},{"hardware",s.physical.info},{"samples_us",samples},{"outputs",downloaded.at("outputs")},{"groups",pass_groups.at(selected)},{"threads",pass_threads.at(selected)},
        {"pass_samples_us",pass_samples},{"pass_groups",pass_groups},{"pass_threads",pass_threads},{"pass_count",passes.size()},{"pass_reflection",reflections},{"reflection",reflections.at(selected)},
        {"pipeline_creation_ms",pipeline_ms},{"upload_wall_ms",resources.upload_ms},{"readback_wall_ms",downloaded.at("readback_wall_ms")},
        {"acceleration_structures",scenes},
        {"reset_wall_ms_total",reset_wall_ms},{"memory_allocations",downloaded.at("memory_allocations")},{"validation_layer",s.debug},{"validation_errors",s.validation_errors},{"available_layers",s.available_layers},
        {"measurement",multi?"ordered compute sequence in one command buffer; shared GPU resources and storage barriers; total includes pass switches and per-pass timestamps; resets/transfers excluded":"one dispatch plus storage-write completion; reset/upload/readback in separate completed submissions; Vulkan GPU timestamps"}};
}
