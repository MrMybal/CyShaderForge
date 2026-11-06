#pragma once
static json run_compute(const json& p) {
    auto all=adapters(); size_t ai=p.value("adapter",0);
    if(ai>=all.size()) throw std::runtime_error("Requested hardware adapter unavailable (no WARP fallback)");
    bool debug=p.value("debug",false); Gpu g(all[ai].adapter.Get(),debug);
    for(auto& resource:p.at("resources")) if(layout::type(resource)=="acceleration_structure") {
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{}; check(g.device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options)),"Query inline ray tier");
        if(options.RaytracingTier<D3D12_RAYTRACING_TIER_1_1) throw std::runtime_error("Inline compute RayQuery requires DXR tier 1.1");
    }
    struct Pass { std::string name; std::array<UINT,3> threads{},groups{}; ComPtr<ID3D12PipelineState> pipeline; };
    auto requests=layout::compute_passes(p,"dxil"); std::vector<Pass> passes;
    auto uploadTime=Clock::now(); ResourceSet bindings(g,p); g.submit(); double uploadMs=ms(uploadTime),pipelineMs=0;
    for(const auto& q:requests) {
        Pass pass; pass.name=q.at("pass_name"); auto dxil=read(path(q.at("dxil"))); pass.threads=reflect_dxil(dxil,q);
        auto values=q.at(q.contains("groups")?"groups":"elements").get<std::vector<UINT>>();
        if(values.size()!=3) throw std::runtime_error("3D dispatch dimensions required");
        for(size_t i=0;i<3;++i) {
            auto count=q.contains("groups")?UINT64(values[i]):(UINT64(values[i])+pass.threads[i]-1)/pass.threads[i];
            if(!count||count>65535) throw std::runtime_error("Dispatch dimension out of range"); pass.groups[i]=UINT(count);
        }
        D3D12_COMPUTE_PIPELINE_STATE_DESC pd{}; pd.pRootSignature=bindings.root.Get(); pd.CS={dxil.data(),dxil.size()};
        auto pt=Clock::now(); check(g.device->CreateComputePipelineState(&pd,IID_PPV_ARGS(&pass.pipeline)),"Create compute pass pipeline"); pipelineMs+=ms(pt);
        passes.push_back(std::move(pass));
    }
    bool multi=passes.size()>1; UINT query_count=multi?2+2*UINT(passes.size()):2;
    D3D12_QUERY_HEAP_DESC qd{}; qd.Count=query_count; qd.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;
    ComPtr<ID3D12QueryHeap> queries; check(g.device->CreateQueryHeap(&qd,IID_PPV_ARGS(&queries)),"Create timestamp heap");
    auto times=g.buffer(UINT64(query_count)*8,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    int warmup=p.value("warmup",8),reps=p.value("repetitions",31);
    if(warmup<0||warmup>1000||reps<1||reps>10000) throw std::runtime_error("Invalid sample counts");
    json samples=json::array(),pass_samples=json::object(),pass_groups=json::object(),pass_threads=json::object();
    for(auto& pass:passes) { pass_samples[pass.name]=json::array(); pass_groups[pass.name]=pass.groups; pass_threads[pass.name]=pass.threads; }
    for(int sample=-warmup;sample<reps;++sample) {
        g.reset(); bindings.reset_outputs(); g.submit(); g.reset(); bindings.bind();
        g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        for(UINT i=0;i<passes.size();++i) {
            auto& pass=passes[i]; g.list->SetPipelineState(pass.pipeline.Get());
            if(multi) g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2+2*i);
            g.list->Dispatch(pass.groups[0],pass.groups[1],pass.groups[2]);
            // A global UAV barrier orders every inter-pass read/write dependency.
            D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; g.list->ResourceBarrier(1,&barrier);
            if(multi) g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,3+2*i);
        }
        g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        g.list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,query_count,times.Get(),0); g.submit();
        UINT64* ticks=nullptr; D3D12_RANGE range{0,SIZE_T(query_count)*8}; check(times->Map(0,&range,reinterpret_cast<void**>(&ticks)),"Map timestamps");
        if(sample>=0) {
            samples.push_back(double(ticks[1]-ticks[0])*1e6/double(g.frequency));
            for(UINT i=0;i<passes.size();++i) pass_samples[passes[i].name].push_back(double(ticks[multi?3+2*i:1]-ticks[multi?2+2*i:0])*1e6/double(g.frequency));
        }
        times->Unmap(0,&emptyRange);
    }
    auto download=bindings.download(); auto info=all[ai].info; info["timestamp_frequency_hz"]=g.frequency; info["debug_layer"]=debug;
    json scenes=json::array(); for(auto& r:bindings.resources) if(r.ray) scenes.push_back(r.ray->info);
    auto selected=multi?p.at("pipeline").at("selected_pass").get<std::string>():passes[0].name;
    return {{"ok",true},{"hardware",info},{"samples_us",samples},{"outputs",download.at("outputs")},{"groups",pass_groups.at(selected)},{"threads",pass_threads.at(selected)},
        {"pass_samples_us",pass_samples},{"pass_groups",pass_groups},{"pass_threads",pass_threads},{"pass_count",passes.size()},
        {"pipeline_creation_ms",pipelineMs},{"upload_wall_ms",uploadMs},{"readback_wall_ms",download.at("readback_wall_ms")},
        {"acceleration_structures",scenes},
        {"measurement",multi?"ordered compute sequence in one command list; shared GPU resources and UAV barriers; total includes pass switches and per-pass timestamps; resets/transfers excluded":"one dispatch plus UAV completion; reset/transfers excluded; direct queue"}};
}
