#pragma once
#include "d3d_ray_reflection.hpp"
static json run_ray_pipeline(const json& p) {
    const auto& config=p.at("pipeline"); auto tables=layout::ray_layout(config); auto all=adapters(); size_t ai=p.value("adapter",0);
    if(ai>=all.size()||!all[ai].info.at("ray_tracing").at("ray_pipeline").get<bool>()) throw std::runtime_error("Selected D3D12 adapter does not support ray pipelines");
    bool debug=p.value("debug",false); Gpu g(all[ai].adapter.Get(),debug); ComPtr<ID3D12Device5> device; check(g.device.As(&device),"Query DXR device");
    ComPtr<ID3D12GraphicsCommandList4> list; check(g.list.As(&list),"Query DXR command list");
    struct Stage { std::string id,kind; std::wstring entry; std::vector<char> bytes; D3D12_EXPORT_DESC export_desc{}; D3D12_DXIL_LIBRARY_DESC library{}; };
    std::vector<Stage> stages; stages.reserve(config.at("stages").size()); json reflected=json::object();
    for(auto it=config.at("stages").begin();it!=config.at("stages").end();++it) {
        Stage stage; stage.id=it.key(); stage.kind=it.value().value("stage",it.key()); stage.entry=path(it.value().at("entry")).wstring(); stage.bytes=read(path(it.value().at("artifact")));
        reflected[stage.id]=reflect_dxil_library(stage.bytes,p,stage.kind); stages.push_back(std::move(stage));
    }
    auto entry=[&](const std::string& kind)->LPCWSTR { for(auto& s:stages) if(s.id==kind) return s.entry.c_str(); return nullptr; };
    auto domain=p.at("elements").get<std::vector<UINT>>(); if(domain.size()!=3) throw std::runtime_error("Ray dispatch requires three dimensions");
    UINT64 total=1; for(auto n:domain) { if(!n||n>(1u<<30)||total>(1ull<<30)/n) throw std::runtime_error("Ray dimensions exceed D3D12 DispatchRays limit"); total*=n; }
    auto start=Clock::now(); ResourceSet resources(g,p); g.submit(); double upload_ms=ms(start); start=Clock::now();
    std::vector<D3D12_STATE_SUBOBJECT> subobjects; subobjects.reserve(stages.size()+tables.at("hit_groups").size()+6);
    for(auto& s:stages) {
        s.export_desc.Name=s.entry.c_str(); s.export_desc.Flags=D3D12_EXPORT_FLAG_NONE;
        s.library.DXILLibrary={s.bytes.data(),s.bytes.size()}; s.library.NumExports=1; s.library.pExports=&s.export_desc;
        subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_DXIL_LIBRARY,&s.library});
    }
    struct Hit { std::wstring name; D3D12_HIT_GROUP_DESC desc{}; }; std::vector<Hit> hits; hits.reserve(tables.at("hit_groups").size());
    for(auto& group:tables.at("hit_groups")) {
        Hit hit; hit.name=path(group.at("name")).wstring(); hit.desc.ClosestHitShaderImport=entry(group.at("closesthit"));
        if(group.contains("anyhit")) hit.desc.AnyHitShaderImport=entry(group.at("anyhit"));
        if(group.contains("intersection")) hit.desc.IntersectionShaderImport=entry(group.at("intersection"));
        hit.desc.Type=group.contains("intersection")?D3D12_HIT_GROUP_TYPE_PROCEDURAL_PRIMITIVE:D3D12_HIT_GROUP_TYPE_TRIANGLES; hits.push_back(std::move(hit));
    }
    for(auto& hit:hits) { hit.desc.HitGroupExport=hit.name.c_str(); subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_HIT_GROUP,&hit.desc}); }
    UINT local_count=config.contains("local_constants")?config.at("local_constants").at("count").get<UINT>():0;
    ComPtr<ID3D12RootSignature> local_root; D3D12_LOCAL_ROOT_SIGNATURE local_desc{}; D3D12_SUBOBJECT_TO_EXPORTS_ASSOCIATION association{}; std::vector<LPCWSTR> local_exports;
    if(local_count) {
        D3D12_ROOT_PARAMETER parameter{}; parameter.ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS; parameter.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        parameter.Constants={config["local_constants"]["register"].get<UINT>(),config["local_constants"]["space"].get<UINT>(),local_count};
        D3D12_ROOT_SIGNATURE_DESC root_desc{1,&parameter,0,nullptr,D3D12_ROOT_SIGNATURE_FLAG_LOCAL_ROOT_SIGNATURE}; ComPtr<ID3DBlob> serialized,error;
        check(D3D12SerializeRootSignature(&root_desc,D3D_ROOT_SIGNATURE_VERSION_1,&serialized,&error),"Serialize local root signature");
        check(g.device->CreateRootSignature(0,serialized->GetBufferPointer(),serialized->GetBufferSize(),IID_PPV_ARGS(&local_root)),"Create local root signature");
        local_desc.pLocalRootSignature=local_root.Get(); size_t index=subobjects.size(); subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_LOCAL_ROOT_SIGNATURE,&local_desc});
        for(auto& stage:stages) if(stage.kind=="raygeneration"||stage.kind=="miss"||stage.kind=="callable") local_exports.push_back(stage.entry.c_str());
        for(auto& hit:hits) local_exports.push_back(hit.name.c_str());
        association={&subobjects[index],UINT(local_exports.size()),local_exports.data()}; subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_SUBOBJECT_TO_EXPORTS_ASSOCIATION,&association});
    }
    D3D12_GLOBAL_ROOT_SIGNATURE root{resources.root.Get()}; subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_GLOBAL_ROOT_SIGNATURE,&root});
    D3D12_RAYTRACING_SHADER_CONFIG shader{config.at("payload_bytes").get<UINT>(),config.at("attribute_bytes").get<UINT>()};
    D3D12_RAYTRACING_PIPELINE_CONFIG recursion{config.at("max_recursion").get<UINT>()};
    if(!recursion.MaxTraceRecursionDepth||recursion.MaxTraceRecursionDepth>8||shader.MaxAttributeSizeInBytes>32||!shader.MaxPayloadSizeInBytes||shader.MaxPayloadSizeInBytes>4096) throw std::runtime_error("Ray payload/attribute/recursion exceeds replay contract");
    subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_SHADER_CONFIG,&shader}); subobjects.push_back({D3D12_STATE_SUBOBJECT_TYPE_RAYTRACING_PIPELINE_CONFIG,&recursion});
    D3D12_STATE_OBJECT_DESC desc{D3D12_STATE_OBJECT_TYPE_RAYTRACING_PIPELINE,UINT(subobjects.size()),subobjects.data()}; ComPtr<ID3D12StateObject> pipeline;
    HRESULT creation=device->CreateStateObject(&desc,IID_PPV_ARGS(&pipeline));
    if(FAILED(creation)) {
        std::ostringstream diagnostic; diagnostic << "Create ray tracing state object HRESULT 0x" << std::hex << unsigned(creation) << "; device reason 0x" << unsigned(g.device->GetDeviceRemovedReason());
        if(g.info_queue) for(UINT64 i=0;i<g.info_queue->GetNumStoredMessages()&&diagnostic.str().size()<16384;++i) {
            SIZE_T size=0; if(SUCCEEDED(g.info_queue->GetMessage(i,nullptr,&size))) { std::vector<char> bytes(size); auto* message=reinterpret_cast<D3D12_MESSAGE*>(bytes.data()); if(SUCCEEDED(g.info_queue->GetMessage(i,message,&size))) diagnostic << "; " << message->pDescription; }
        }
        throw std::runtime_error(diagnostic.str());
    } ComPtr<ID3D12StateObjectProperties> properties; check(pipeline.As(&properties),"Query ray state properties");
    double pipeline_ms=ms(start); start=Clock::now();
    constexpr UINT identifier_bytes=D3D12_SHADER_IDENTIFIER_SIZE_IN_BYTES,alignment=D3D12_RAYTRACING_SHADER_TABLE_BYTE_ALIGNMENT;
    UINT stride=(identifier_bytes+local_count*4+31)/32*32; std::array<UINT64,4> offsets{},sizes{}; UINT64 bytes=0;
    std::array<std::string,4> kinds={"raygeneration","miss","hit","callable"};
    for(size_t i=0;i<4;++i) { offsets[i]=(bytes+alignment-1)/alignment*alignment; sizes[i]=tables.at(kinds[i]).size()*stride; bytes=offsets[i]+sizes[i]; }
    auto table=g.buffer(bytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ); void* mapped=nullptr; check(table->Map(0,&emptyRange,&mapped),"Map shader tables"); std::memset(mapped,0,size_t(bytes));
    for(size_t i=0;i<4;++i) for(size_t j=0;j<tables.at(kinds[i]).size();++j) {
        auto& record=tables.at(kinds[i])[j]; std::wstring name;
        if(i==2) name=path(record.at("shader")).wstring(); else { auto* exported=entry(record.at("shader")); if(!exported) throw std::runtime_error("Shader record references an undeclared library"); name=exported; }
        const void* identifier=properties->GetShaderIdentifier(name.c_str()); if(!identifier) throw std::runtime_error("Ray shader export identifier unavailable");
        auto* dest=static_cast<char*>(mapped)+offsets[i]+j*stride; std::memcpy(dest,identifier,identifier_bytes);
        auto constants=record.at("constants").get<std::vector<UINT>>(); if(!constants.empty()) std::memcpy(dest+identifier_bytes,constants.data(),constants.size()*4);
    }
    table->Unmap(0,nullptr); double table_ms=ms(start); auto base=table->GetGPUVirtualAddress();
    D3D12_DISPATCH_RAYS_DESC dispatch{}; dispatch.RayGenerationShaderRecord={base+offsets[0],sizes[0]}; dispatch.MissShaderTable={base+offsets[1],sizes[1],stride}; dispatch.HitGroupTable={base+offsets[2],sizes[2],stride};
    if(sizes[3]) dispatch.CallableShaderTable={base+offsets[3],sizes[3],stride}; dispatch.Width=domain[0]; dispatch.Height=domain[1]; dispatch.Depth=domain[2];
    D3D12_QUERY_HEAP_DESC qd{}; qd.Count=2; qd.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; ComPtr<ID3D12QueryHeap> queries; check(g.device->CreateQueryHeap(&qd,IID_PPV_ARGS(&queries)),"Create ray timestamps");
    auto times=g.buffer(16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST); int warmup=p.value("warmup",8),reps=p.value("repetitions",31);
    if(warmup<0||warmup>1000||reps<1||reps>10000) throw std::runtime_error("Invalid sample counts"); json samples=json::array();
    for(int sample=-warmup;sample<reps;++sample) {
        g.reset(); resources.reset_outputs(); g.submit(); g.reset(); resources.bind(); list->SetPipelineState1(pipeline.Get());
        list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0); list->DispatchRays(&dispatch);
        D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; list->ResourceBarrier(1,&barrier);
        list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1); list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,times.Get(),0); g.submit();
        UINT64* ticks=nullptr; D3D12_RANGE range{0,16}; check(times->Map(0,&range,reinterpret_cast<void**>(&ticks)),"Map ray timestamps");
        if(sample>=0) samples.push_back(double(ticks[1]-ticks[0])*1e6/double(g.frequency)); times->Unmap(0,&emptyRange);
    }
    auto downloaded=resources.download(); auto hardware=all[ai].info; hardware["timestamp_frequency_hz"]=g.frequency; hardware["debug_layer"]=debug;
    json scenes=json::array(); for(auto& r:resources.resources) if(r.ray) scenes.push_back(r.ray->info);
    return {{"ok",true},{"hardware",hardware},{"samples_us",samples},{"outputs",downloaded.at("outputs")},{"groups",domain},{"threads",{0,0,0}},{"dispatch_kind","rays"},
        {"ray_stages",reflected},{"acceleration_structures",scenes},{"shader_tables",{{"record_bytes",stride},{"table_alignment",alignment},{"hit_group",tables.at("hit_groups")[0].contains("intersection")?"procedural":"triangles"},{"callable_records",tables.at("callable").size()},{"local_root_arguments",local_count>0},{"local_constant_bytes",local_count*4},{"layout",tables},{"hit_records",tables.at("hit").size()},{"miss_records",tables.at("miss").size()}}},
        {"pipeline_creation_ms",pipeline_ms},{"shader_table_creation_wall_ms",table_ms},{"upload_wall_ms",upload_ms},{"readback_wall_ms",downloaded.at("readback_wall_ms")},
        {"measurement","one DispatchRays plus UAV completion; AS builds, shader table/pipeline creation, resets and transfers excluded"}};
}
