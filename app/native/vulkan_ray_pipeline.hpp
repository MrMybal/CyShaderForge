#pragma once
static void check_ray_record_layout(const std::vector<uint32_t>& words,uint32_t count) {
    auto shape=mesh_payload_signature(words,SpvStorageClassShaderRecordBufferKHR); if(shape.empty()) return;
    if(!count||shape.size()!=1||shared_memory_bytes(words,SpvStorageClassShaderRecordBufferKHR)>uint64_t(count)*4) throw std::runtime_error("Shader record buffer exceeds declared local constants");
    auto& structure=shape[0]; if(structure[0]!=uint32_t(SpvOpTypeStruct)) throw std::runtime_error("Shader record must be a flat uint32 structure");
    std::vector<uint32_t> offsets; uint32_t offset=0;
    for(size_t i=1;i<structure.size();++i) {
        auto type=structure[i]; uint32_t components=1; if(type[0]==uint32_t(SpvOpTypeVector)) { components=type[1]; type=type[2]; }
        if(type[0]!=uint32_t(SpvOpTypeInt)||type[1]!=json::array({32,0})) throw std::runtime_error("Shader records require uint32 scalar/vector fields");
        offsets.push_back(offset); offset+=components*4;
    }
    std::map<uint32_t,uint32_t> pointers; std::vector<uint32_t> records; std::map<std::pair<uint32_t,uint32_t>,uint32_t> decorations;
    for(size_t at=5;at<words.size();) {
        uint32_t n=words[at]>>16; auto op=SpvOp(words[at]&0xffff); if(!n||at+n>words.size()) throw std::runtime_error("Malformed shader record layout");
        if(op==SpvOpTypePointer&&n==4) pointers[words[at+1]]=words[at+3];
        if(op==SpvOpVariable&&n>=4&&words[at+3]==SpvStorageClassShaderRecordBufferKHR) records.push_back(words[at+1]);
        if(op==SpvOpMemberDecorate&&n==5&&words[at+3]==SpvDecorationOffset) decorations[{words[at+1],words[at+2]}]=words[at+4]; at+=n;
    }
    for(auto pointer:records) for(uint32_t i=0;i<offsets.size();++i) if(!decorations.contains({pointers.at(pointer),i})||decorations.at({pointers.at(pointer),i})!=offsets[i]) throw std::runtime_error("Shader record fields must be densely packed without cbuffer padding gaps");
}
static json run_ray_pipeline(const json& p) {
    Session s(p.value("debug",false)); s.open(p.value("adapter",size_t(0)));
    if(!s.physical.info.at("ray_tracing").at("ray_pipeline").get<bool>()) throw std::runtime_error("Selected Vulkan GPU does not support ray pipelines");
    const auto& config=p.at("pipeline"); auto tables=layout::ray_layout(config);
    uint32_t local_count=config.contains("local_constants")?config.at("local_constants").at("count").get<uint32_t>():0; auto& props=s.physical.ray_props;
    auto recursion=config.at("max_recursion").get<uint32_t>(),payload=config.at("payload_bytes").get<uint32_t>(),attribute=config.at("attribute_bytes").get<uint32_t>();
    if(!recursion||recursion>8||recursion>props.maxRayRecursionDepth||!payload||payload>4096||!attribute||attribute>32||attribute>props.maxRayHitAttributeSize) throw std::runtime_error("Ray recursion/payload/attribute exceeds replay or GPU limits");
    std::map<std::string,VkShaderStageFlagBits> kinds={{"raygeneration",VK_SHADER_STAGE_RAYGEN_BIT_KHR},{"miss",VK_SHADER_STAGE_MISS_BIT_KHR},{"closesthit",VK_SHADER_STAGE_CLOSEST_HIT_BIT_KHR},{"anyhit",VK_SHADER_STAGE_ANY_HIT_BIT_KHR},{"intersection",VK_SHADER_STAGE_INTERSECTION_BIT_KHR},{"callable",VK_SHADER_STAGE_CALLABLE_BIT_KHR}};
    std::vector<VkPipelineShaderStageCreateInfo> stages; std::vector<std::string> entries; entries.reserve(config.at("stages").size()); std::map<std::string,uint32_t> indices;
    json reflected=json::object(); std::map<std::string,json> signatures;
    for(auto it=config.at("stages").begin();it!=config.at("stages").end();++it) {
        auto q=p; q["spirv"]=it.value().at("artifact"); q["entry"]=it.value().at("entry"); q["stage"]=it.value().value("stage",it.key());
        Reflection reflection(q); reflection.check_device(s.physical);
        for(auto [storage,family,budget]:std::vector<std::tuple<SpvStorageClass,std::string,uint32_t>>{
            {SpvStorageClassRayPayloadKHR,"ray",payload},{SpvStorageClassIncomingRayPayloadKHR,"ray",payload},
            {SpvStorageClassCallableDataKHR,"callable",payload},{SpvStorageClassIncomingCallableDataKHR,"callable",payload},{SpvStorageClassHitAttributeKHR,"attribute",attribute}}) {
            auto shape=mesh_payload_signature(reflection.words,storage);
            if(shape.size()>1) throw std::runtime_error("Replay supports one payload per storage class");
            if(!shape.empty()) {
                if(shared_memory_bytes(reflection.words,storage)>budget) throw std::runtime_error("Ray payload/attribute exceeds declared byte budget");
                if(signatures.contains(family)&&signatures.at(family)!=shape) throw std::runtime_error("Ray payload/attribute type mismatch across stages"); signatures[family]=shape;
            }
        }
        check_ray_record_layout(reflection.words,local_count);
        VkShaderModuleCreateInfo mi{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO}; mi.codeSize=reflection.words.size()*4; mi.pCode=reflection.words.data(); VkShaderModule module{};
        check(vkCreateShaderModule(s.device,&mi,nullptr,&module),"Create ray shader module"); s.modules.push_back(module); entries.push_back(it.value().at("entry"));
        VkPipelineShaderStageCreateInfo stage{VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO}; stage.module=module; stage.stage=kinds.at(q.at("stage").get<std::string>()); stage.pName=entries.back().c_str();
        indices[it.key()]=uint32_t(stages.size()); stages.push_back(stage); reflected[it.key()]=reflection.info();
    }
    auto index=[&](const std::string& kind) { return indices.contains(kind)?indices.at(kind):VK_SHADER_UNUSED_KHR; };
    VkShaderStageFlags visibility=0; for(auto& stage:stages) visibility|=stage.stage;
    VulkanResources resources(s,p,visibility); auto start=Clock::now();
    std::vector<VkRayTracingShaderGroupCreateInfoKHR> groups;
    auto group=[&](VkRayTracingShaderGroupTypeKHR type,uint32_t general,uint32_t closest,uint32_t any,uint32_t intersection) {
        VkRayTracingShaderGroupCreateInfoKHR g{VK_STRUCTURE_TYPE_RAY_TRACING_SHADER_GROUP_CREATE_INFO_KHR}; g.type=type; g.generalShader=general; g.closestHitShader=closest; g.anyHitShader=any; g.intersectionShader=intersection; groups.push_back(g);
    };
    std::map<std::string,uint32_t> record_groups;
    for(auto& stage:config.at("stages").items()) {
        auto kind=stage.value().value("stage",stage.key()); if(kind!="raygeneration"&&kind!="miss"&&kind!="callable") continue;
        record_groups[stage.key()]=uint32_t(groups.size()); group(VK_RAY_TRACING_SHADER_GROUP_TYPE_GENERAL_KHR,index(stage.key()),VK_SHADER_UNUSED_KHR,VK_SHADER_UNUSED_KHR,VK_SHADER_UNUSED_KHR);
    }
    bool procedural=tables.at("hit_groups")[0].contains("intersection");
    for(auto& hit:tables.at("hit_groups")) {
        auto optional=[&](const std::string& name) { return hit.contains(name)?index(hit.at(name)):VK_SHADER_UNUSED_KHR; };
        record_groups[hit.at("name").get<std::string>()]=uint32_t(groups.size());
        group(hit.contains("intersection")?VK_RAY_TRACING_SHADER_GROUP_TYPE_PROCEDURAL_HIT_GROUP_KHR:VK_RAY_TRACING_SHADER_GROUP_TYPE_TRIANGLES_HIT_GROUP_KHR,VK_SHADER_UNUSED_KHR,index(hit.at("closesthit")),optional("anyhit"),optional("intersection"));
    }
    VkRayTracingPipelineCreateInfoKHR ci{VK_STRUCTURE_TYPE_RAY_TRACING_PIPELINE_CREATE_INFO_KHR}; ci.stageCount=uint32_t(stages.size()); ci.pStages=stages.data(); ci.groupCount=uint32_t(groups.size()); ci.pGroups=groups.data(); ci.layout=s.pipeline_layout; ci.maxPipelineRayRecursionDepth=recursion;
    check(vkCreateRayTracingPipelinesKHR(s.device,VK_NULL_HANDLE,VK_NULL_HANDLE,1,&ci,nullptr,&s.pipeline),"Create ray tracing pipeline"); double pipeline_ms=ms(start); start=Clock::now();
    auto align=[](uint64_t value,uint64_t alignment) { if(!alignment) throw std::runtime_error("Invalid shader table alignment"); return (value+alignment-1)/alignment*alignment; };
    if(props.shaderGroupHandleSize%4) throw std::runtime_error("Shader handle size does not support packed uint32 record data");
    uint64_t stride=align(props.shaderGroupHandleSize+local_count*4,props.shaderGroupHandleAlignment);
    if(!stride||stride>props.maxShaderGroupStride) throw std::runtime_error("Shader table stride exceeds GPU limit");
    std::array<std::string,4> table_kinds={"raygeneration","miss","hit","callable"}; std::array<uint64_t,4> offsets{},sizes{}; uint64_t total_bytes=0;
    for(size_t i=0;i<4;++i) { offsets[i]=align(total_bytes,props.shaderGroupBaseAlignment); sizes[i]=stride*tables.at(table_kinds[i]).size(); total_bytes=offsets[i]+sizes[i]; }
    auto& table=s.buffer(total_bytes+props.shaderGroupBaseAlignment,VK_BUFFER_USAGE_SHADER_BINDING_TABLE_BIT_KHR|VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    auto raw_address=buffer_address(s,table),base=align(raw_address,props.shaderGroupBaseAlignment); std::vector<char> handles(groups.size()*props.shaderGroupHandleSize),records(size_t(table.size),0);
    check(vkGetRayTracingShaderGroupHandlesKHR(s.device,s.pipeline,0,uint32_t(groups.size()),handles.size(),handles.data()),"Get ray shader group handles");
    for(size_t i=0;i<4;++i) for(size_t j=0;j<tables.at(table_kinds[i]).size();++j) {
        auto& r=tables.at(table_kinds[i])[j]; auto* dest=records.data()+size_t(base-raw_address+offsets[i]+j*stride); auto group_index=record_groups.at(r.at("shader").get<std::string>());
        std::memcpy(dest,handles.data()+group_index*props.shaderGroupHandleSize,props.shaderGroupHandleSize);
        auto constants=r.at("constants").get<std::vector<uint32_t>>(); if(!constants.empty()) std::memcpy(dest+props.shaderGroupHandleSize,constants.data(),constants.size()*4);
    }
    s.write(table,records.data(),records.size()); std::array<VkStridedDeviceAddressRegionKHR,4> regions{};
    for(size_t i=0;i<4;++i) if(sizes[i]) regions[i]={base+offsets[i],stride,sizes[i]}; double table_ms=ms(start);
    auto domain=p.at("elements").get<std::vector<uint32_t>>(); if(domain.size()!=3) throw std::runtime_error("Ray dispatch requires three dimensions"); uint64_t total=1;
    for(size_t i=0;i<3;++i) { auto maximum=uint64_t(s.physical.properties.limits.maxComputeWorkGroupCount[i])*s.physical.properties.limits.maxComputeWorkGroupSize[i]; if(!domain[i]||domain[i]>maximum||total>props.maxRayDispatchInvocationCount/domain[i]) throw std::runtime_error("Ray dimensions exceed Vulkan limits"); total*=domain[i]; }
    VkQueryPoolCreateInfo qci{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO}; qci.queryType=VK_QUERY_TYPE_TIMESTAMP; qci.queryCount=2; check(vkCreateQueryPool(s.device,&qci,nullptr,&s.queries),"Create ray timestamps");
    int warmup=p.value("warmup",8),reps=p.value("repetitions",31); if(warmup<0||warmup>1000||reps<1||reps>10000) throw std::runtime_error("Invalid sample counts"); json samples=json::array(); double reset_ms=0;
    for(int sample=-warmup;sample<reps;++sample) {
        auto reset=Clock::now(); s.begin(); resources.reset_outputs(); vkCmdResetQueryPool(s.command,s.queries,0,2); s.submit(); reset_ms+=ms(reset);
        s.begin(); resources.bind(VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR); vkCmdBindPipeline(s.command,VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR,s.pipeline); vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,s.queries,0);
        vkCmdTraceRaysKHR(s.command,&regions[0],&regions[1],&regions[2],&regions[3],domain[0],domain[1],domain[2]);
        VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER}; barrier.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT; barrier.dstAccessMask=VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT;
        vkCmdPipelineBarrier(s.command,VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR,VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR,0,1,&barrier,0,nullptr,0,nullptr); vkCmdWriteTimestamp(s.command,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,s.queries,1); s.submit();
        std::array<uint64_t,4> ticks{}; check(vkGetQueryPoolResults(s.device,s.queries,0,2,sizeof(ticks),ticks.data(),16,VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WITH_AVAILABILITY_BIT),"Read ray timestamps");
        if(!ticks[1]||!ticks[3]) throw std::runtime_error("GPU timestamp unavailable after fence"); uint64_t delta=ticks[2]-ticks[0]; if(s.physical.valid_bits<64) delta&=(uint64_t(1)<<s.physical.valid_bits)-1;
        if(sample>=0) samples.push_back(double(delta)*s.physical.properties.limits.timestampPeriod/1000.);
    }
    auto downloaded=resources.download(); json scenes=json::array(); for(auto& r:resources.resources) if(r.acceleration) scenes.push_back(r.acceleration_info);
    return {{"ok",true},{"hardware",s.physical.info},{"samples_us",samples},{"outputs",downloaded.at("outputs")},{"groups",domain},{"threads",{0,0,0}},{"dispatch_kind","rays"},
        {"ray_stages",reflected},{"acceleration_structures",scenes},{"shader_tables",{{"record_bytes",stride},{"handle_bytes",props.shaderGroupHandleSize},{"table_alignment",props.shaderGroupBaseAlignment},{"hit_group",procedural?"procedural":"triangles"},{"callable_records",tables.at("callable").size()},{"local_root_arguments",local_count>0},{"local_constant_bytes",local_count*4},{"layout",tables},{"hit_records",tables.at("hit").size()},{"miss_records",tables.at("miss").size()},{"payload_signatures",signatures}}},
        {"pipeline_creation_ms",pipeline_ms},{"shader_table_creation_wall_ms",table_ms},{"upload_wall_ms",resources.upload_ms},{"readback_wall_ms",downloaded.at("readback_wall_ms")},{"reset_wall_ms_total",reset_ms},
        {"validation_layer",s.debug},{"validation_errors",s.validation_errors},{"available_layers",s.available_layers},
        {"measurement","one vkCmdTraceRaysKHR plus storage-write completion; AS builds, shader table/pipeline creation, resets and transfers excluded"}};
}
