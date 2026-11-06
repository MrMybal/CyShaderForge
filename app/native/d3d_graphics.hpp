#pragma once
#include "d3d_mesh.hpp"
static D3D12_BLEND dx_blend(const std::string& name) {
    static const std::map<std::string,D3D12_BLEND> values={{"zero",D3D12_BLEND_ZERO},{"one",D3D12_BLEND_ONE},{"src_color",D3D12_BLEND_SRC_COLOR},{"one_minus_src_color",D3D12_BLEND_INV_SRC_COLOR},{"dst_color",D3D12_BLEND_DEST_COLOR},{"one_minus_dst_color",D3D12_BLEND_INV_DEST_COLOR},{"src_alpha",D3D12_BLEND_SRC_ALPHA},{"one_minus_src_alpha",D3D12_BLEND_INV_SRC_ALPHA},{"dst_alpha",D3D12_BLEND_DEST_ALPHA},{"one_minus_dst_alpha",D3D12_BLEND_INV_DEST_ALPHA},{"constant",D3D12_BLEND_BLEND_FACTOR},{"one_minus_constant",D3D12_BLEND_INV_BLEND_FACTOR},{"src_alpha_saturate",D3D12_BLEND_SRC_ALPHA_SAT}};
    return values.at(name);
}
static D3D12_DEPTH_STENCILOP_DESC dx_stencil(const json& f) {
    return {D3D12_STENCIL_OP(layout::stencil(f.value("fail","keep"))+1),D3D12_STENCIL_OP(layout::stencil(f.value("depth_fail","keep"))+1),D3D12_STENCIL_OP(layout::stencil(f.value("pass","keep"))+1),D3D12_COMPARISON_FUNC(layout::compare(f.value("compare","always"))+1)};
}
// Draw completion is timed. Clears, MSAA color resolve and readback are separate.
static json run_graphics(const json& p) {
    auto all=adapters(); size_t ai=p.value("adapter",0u); if(ai>=all.size()) throw std::runtime_error("Hardware adapter unavailable");
    Gpu g(all[ai].adapter.Get(),p.value("debug",false)); auto& cfg=p.at("pipeline"); auto targets=layout::targets(cfg); auto depth=cfg.value("depth_stencil",json::object()); UINT count=cfg.value("samples",1u);
    if(targets.empty()||targets.size()>8||(count!=1&&count!=2&&count!=4&&count!=8)) throw std::runtime_error("Invalid raster attachment/sample count");
    if(count>1&&(depth.contains("depth_output")||depth.contains("stencil_output"))) throw std::runtime_error("Multisampled depth/stencil readback is not implemented");
    bool mesh=cfg.at("stages").contains("mesh"); ComPtr<ID3D12GraphicsCommandList6> mesh_list; std::vector<UINT> mesh_groups;
    if(mesh) {
        if(!all[ai].info.at("graphics_features").at("mesh").get<bool>()) throw std::runtime_error("Mesh shaders unsupported on selected D3D12 GPU");
        check(g.list.As(&mesh_list),"Mesh dispatch requires ID3D12GraphicsCommandList6"); mesh_groups=cfg.at("draw").at("mesh_groups").get<std::vector<UINT>>();
        UINT64 total=1; if(mesh_groups.size()!=3) throw std::runtime_error("Mesh dispatch requires three group dimensions"); for(auto n:mesh_groups) { if(n>65535) throw std::runtime_error("D3D12 mesh group dimension exceeds 65535"); total*=n; } if(total>=4194304) throw std::runtime_error("D3D12 mesh group product must be below 2^22");
    }
    std::map<std::string,std::vector<char>> stages; json stage_threads=json::object(),stage_interfaces=json::object();
    for(auto& [stage,item]:cfg.at("stages").items()) { stages[stage]=read(path(item.at("artifact"))); json info; auto threads=reflect_dxil(stages[stage],p,false,stage,&info); if(stage=="mesh"||stage=="amplification") { stage_threads[stage]=threads; stage_interfaces[stage]=info; } }
    if(mesh&&stages.contains("amplification")&&stage_interfaces["mesh"]["payload_bytes"]!=stage_interfaces["amplification"]["payload_bytes"]) throw std::runtime_error("Amplification/mesh payload sizes differ");
    auto upload_start=Clock::now(); ResourceSet bindings(g,p); g.submit(); double upload_ms=ms(upload_start);
    auto extent=targets[0].at("extent").get<std::vector<UINT>>(); if(extent.size()!=2||!extent[0]||!extent[1]||extent[0]>16384||extent[1]>16384) throw std::runtime_error("Invalid raster target extent");
    D3D12_HEAP_PROPERTIES hp{}; hp.Type=D3D12_HEAP_TYPE_DEFAULT;
    auto create_image=[&](DXGI_FORMAT format,bool ds,UINT samples,D3D12_RESOURCE_STATES state) {
        D3D12_FEATURE_DATA_MULTISAMPLE_QUALITY_LEVELS quality{format,samples,D3D12_MULTISAMPLE_QUALITY_LEVELS_FLAG_NONE,0}; check(g.device->CheckFeatureSupport(D3D12_FEATURE_MULTISAMPLE_QUALITY_LEVELS,&quality,sizeof(quality)),"Check attachment sample count"); if(!quality.NumQualityLevels) throw std::runtime_error("Attachment sample count unsupported");
        D3D12_RESOURCE_DESC desc{}; desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D; desc.Width=extent[0]; desc.Height=extent[1]; desc.DepthOrArraySize=desc.MipLevels=1; desc.Format=format; desc.SampleDesc.Count=samples; desc.Flags=ds?D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL:D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        ComPtr<ID3D12Resource> image; check(g.device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&image)),"Create raster attachment"); return image;
    };
    struct Color { ComPtr<ID3D12Resource> image,resolved; D3D12_CPU_DESCRIPTOR_HANDLE view{}; DXGI_FORMAT format; };
    struct Output { ComPtr<ID3D12Resource> image,readback; D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint{}; UINT64 size=0,row=0; UINT plane=0; std::string name,file; };
    std::vector<Color> colors; std::vector<Output> outputs;
    auto add_output=[&](ComPtr<ID3D12Resource> image,UINT plane,UINT bytes,const std::string& name,const std::string& file) {
        Output o; o.image=image; o.plane=plane; o.name=name; o.file=file; o.row=UINT64(extent[0])*bytes; auto desc=image->GetDesc(); UINT64 row_size=0;
        g.device->GetCopyableFootprints(&desc,plane,1,0,&o.footprint,nullptr,&row_size,&o.size); if(row_size!=o.row) throw std::runtime_error("Unexpected depth/color readback plane layout");
        o.readback=g.buffer(o.size,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST); outputs.push_back(o);
    };
    D3D12_DESCRIPTOR_HEAP_DESC hd{}; hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV; hd.NumDescriptors=UINT(targets.size()); ComPtr<ID3D12DescriptorHeap> heap;
    check(g.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap)),"Create RTV heap"); auto rtv=heap->GetCPUDescriptorHandleForHeapStart(); UINT step=g.device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    for(auto& t:targets) {
        if(t.at("extent")!=targets[0].at("extent")) throw std::runtime_error("Attachment extents differ"); Color c; c.format=dxgi_format(t.at("format"));
        D3D12_FEATURE_DATA_FORMAT_SUPPORT support{c.format}; check(g.device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&support,sizeof(support)),"Render target format support");
        if(!(support.Support1&D3D12_FORMAT_SUPPORT1_RENDER_TARGET)) throw std::runtime_error("Render target format unsupported");
        if(count>1&&!(support.Support1&D3D12_FORMAT_SUPPORT1_MULTISAMPLE_RESOLVE)) throw std::runtime_error("Render target format cannot resolve MSAA");
        if(t.value("blend",json::object()).value("enable",false)&&!(support.Support1&D3D12_FORMAT_SUPPORT1_BLENDABLE)) throw std::runtime_error("Render target format cannot blend");
        c.image=create_image(c.format,false,count,D3D12_RESOURCE_STATE_RENDER_TARGET); c.view=rtv; g.device->CreateRenderTargetView(c.image.Get(),nullptr,c.view); rtv.ptr+=step;
        if(count>1) c.resolved=create_image(c.format,false,1,D3D12_RESOURCE_STATE_RESOLVE_DEST);
        add_output(count>1?c.resolved:c.image,0,layout::format_bytes(t.at("format")),t.at("name"),t.at("output")); colors.push_back(c);
    }
    ComPtr<ID3D12Resource> depth_image; ComPtr<ID3D12DescriptorHeap> depth_heap; D3D12_CPU_DESCRIPTOR_HANDLE dsv{}; DXGI_FORMAT depth_format=DXGI_FORMAT_UNKNOWN;
    if(!depth.empty()) {
        bool stencil=depth.at("format")=="d32_float_s8_uint"; depth_format=stencil?DXGI_FORMAT_D32_FLOAT_S8X24_UINT:DXGI_FORMAT_D32_FLOAT;
        depth_image=create_image(depth_format,true,count,D3D12_RESOURCE_STATE_DEPTH_WRITE); hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_DSV; hd.NumDescriptors=1;
        check(g.device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&depth_heap)),"Create DSV heap"); dsv=depth_heap->GetCPUDescriptorHandleForHeapStart(); g.device->CreateDepthStencilView(depth_image.Get(),nullptr,dsv);
        if(depth.contains("depth_output")) add_output(depth_image,0,4,depth.at("depth_output"),depth.at("depth_output_path"));
        if(depth.contains("stencil_output")) { if(!stencil) throw std::runtime_error("Stencil readback requires stencil format"); add_output(depth_image,1,1,depth.at("stencil_output"),depth.at("stencil_output_path")); }
    }
    D3D12_GRAPHICS_PIPELINE_STATE_DESC pd{}; pd.pRootSignature=bindings.root.Get();
    auto bytecode=[&](const std::string& name)->D3D12_SHADER_BYTECODE { if(!stages.contains(name)) return {}; auto& bytes=stages.at(name); return {bytes.data(),bytes.size()}; };
    pd.VS=bytecode("vertex"); pd.PS=bytecode("pixel"); pd.GS=bytecode("geometry"); pd.HS=bytecode("hull"); pd.DS=bytecode("domain");
    std::vector<D3D12_INPUT_ELEMENT_DESC> attributes; const auto attributes_cfg=cfg.value("attributes",json::array());
    for(auto& a:attributes_cfg) { D3D12_INPUT_ELEMENT_DESC d{}; d.SemanticName=a.at("semantic").get_ref<const std::string&>().c_str(); d.SemanticIndex=a.value("semantic_index",0u); d.Format=dxgi_format(a.at("format")); d.InputSlot=a.value("slot",0u); d.AlignedByteOffset=a.at("offset"); bool instance=a.value("per_instance",false); d.InputSlotClass=instance?D3D12_INPUT_CLASSIFICATION_PER_INSTANCE_DATA:D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA; d.InstanceDataStepRate=instance?1:0; attributes.push_back(d); }
    pd.InputLayout={attributes.data(),UINT(attributes.size())}; pd.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID; pd.RasterizerState.CullMode=D3D12_CULL_MODE_NONE; pd.RasterizerState.DepthClipEnable=TRUE; pd.RasterizerState.MultisampleEnable=count>1;
    pd.BlendState.IndependentBlendEnable=TRUE; pd.BlendState.AlphaToCoverageEnable=cfg.value("alpha_to_coverage",false);
    for(size_t i=0;i<colors.size();++i) {
        auto b=targets[i].value("blend",json::object()); auto& out=pd.BlendState.RenderTarget[i]; out.BlendEnable=b.value("enable",false); out.RenderTargetWriteMask=UINT8(layout::write_mask(b));
        out.SrcBlend=dx_blend(b.value("src_color","one")); out.DestBlend=dx_blend(b.value("dst_color","zero")); out.BlendOp=D3D12_BLEND_OP(layout::blend_op(b.value("color_op","add"))+1);
        out.SrcBlendAlpha=dx_blend(b.value("src_alpha","one")); out.DestBlendAlpha=dx_blend(b.value("dst_alpha","zero")); out.BlendOpAlpha=D3D12_BLEND_OP(layout::blend_op(b.value("alpha_op","add"))+1); pd.RTVFormats[i]=colors[i].format;
    }
    pd.DepthStencilState.DepthEnable=!depth.empty()&&depth.value("depth_test",true); pd.DepthStencilState.DepthWriteMask=depth.value("depth_write",true)?D3D12_DEPTH_WRITE_MASK_ALL:D3D12_DEPTH_WRITE_MASK_ZERO; pd.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC(layout::compare(depth.value("depth_compare","less"))+1);
    pd.DepthStencilState.StencilEnable=depth.value("stencil_test",false); pd.DepthStencilState.StencilReadMask=UINT8(depth.value("stencil_read_mask",255u)); pd.DepthStencilState.StencilWriteMask=UINT8(depth.value("stencil_write_mask",255u)); pd.DepthStencilState.FrontFace=dx_stencil(depth.value("front",json::object())); pd.DepthStencilState.BackFace=dx_stencil(depth.value("back",json::object())); pd.DSVFormat=depth_format;
    auto& draw=cfg.at("draw"); auto topology=draw.value("topology","triangle_list"); pd.PrimitiveTopologyType=topology=="patch_list"?D3D12_PRIMITIVE_TOPOLOGY_TYPE_PATCH:topology=="point_list"?D3D12_PRIMITIVE_TOPOLOGY_TYPE_POINT:topology=="line_list"?D3D12_PRIMITIVE_TOPOLOGY_TYPE_LINE:D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    if(mesh) { auto topology=stage_interfaces["mesh"].at("output_topology").get<unsigned>(); if(topology!=1&&topology!=2) throw std::runtime_error("Unsupported DXIL mesh output topology"); pd.PrimitiveTopologyType=topology==1?D3D12_PRIMITIVE_TOPOLOGY_TYPE_LINE:D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE; }
    pd.SampleMask=UINT_MAX; pd.NumRenderTargets=UINT(colors.size()); pd.SampleDesc.Count=count;
    ComPtr<ID3D12PipelineState> pipeline; auto pipeline_start=Clock::now(); if(mesh) create_mesh_pipeline(g,pd,stages,pipeline); else check(g.device->CreateGraphicsPipelineState(&pd,IID_PPV_ARGS(&pipeline)),"Create graphics pipeline"); double pipeline_ms=ms(pipeline_start);
    D3D12_QUERY_HEAP_DESC qd{}; qd.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP; qd.Count=2; ComPtr<ID3D12QueryHeap> queries; check(g.device->CreateQueryHeap(&qd,IID_PPV_ARGS(&queries)),"Create draw timestamp queries"); auto times=g.buffer(16,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
    int warmup=p.value("warmup",8),repetitions=p.value("repetitions",31); if(warmup<0||warmup>1000||repetitions<1||repetitions>10000) throw std::runtime_error("Invalid draw sample counts");
    D3D12_VIEWPORT viewport{0,0,float(extent[0]),float(extent[1]),0,1}; D3D12_RECT scissor{0,0,LONG(extent[0]),LONG(extent[1])};
    auto native_topology=topology=="patch_list"?D3D_PRIMITIVE_TOPOLOGY(D3D_PRIMITIVE_TOPOLOGY_1_CONTROL_POINT_PATCHLIST+draw.value("patch_control_points",3u)-1):topology=="point_list"?D3D_PRIMITIVE_TOPOLOGY_POINTLIST:topology=="line_list"?D3D_PRIMITIVE_TOPOLOGY_LINELIST:D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST;
    json measured=json::array(); bool completed=false; double reset_ms=0;
    for(int sample=-warmup;sample<repetitions;++sample) {
        auto reset_start=Clock::now(); g.reset(); bindings.reset_outputs();
        for(size_t i=0;i<colors.size();++i) { auto& c=colors[i]; if(completed) g.transition(c.image.Get(),count>1?D3D12_RESOURCE_STATE_RESOLVE_SOURCE:D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_RENDER_TARGET); auto clear=targets[i].value("clear",std::vector<float>{0,0,0,0}); g.list->ClearRenderTargetView(c.view,clear.data(),0,nullptr); }
        if(depth_image) { if(completed) g.transition(depth_image.Get(),D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_DEPTH_WRITE); g.list->ClearDepthStencilView(dsv,D3D12_CLEAR_FLAGS(D3D12_CLEAR_FLAG_DEPTH|(depth_format==DXGI_FORMAT_D32_FLOAT_S8X24_UINT?D3D12_CLEAR_FLAG_STENCIL:0)),depth.value("clear_depth",1.0f),UINT8(depth.value("clear_stencil",0u)),0,nullptr); }
        g.submit(); reset_ms+=ms(reset_start); g.reset(); g.list->SetPipelineState(pipeline.Get()); bindings.bind(true); g.list->RSSetViewports(1,&viewport); g.list->RSSetScissorRects(1,&scissor);
        auto start=heap->GetCPUDescriptorHandleForHeapStart(); g.list->OMSetRenderTargets(UINT(colors.size()),&start,TRUE,depth_image?&dsv:nullptr); if(!mesh) g.list->IASetPrimitiveTopology(native_topology);
        auto constants=cfg.value("blend_constants",std::vector<float>{0,0,0,0}); g.list->OMSetBlendFactor(constants.data()); g.list->OMSetStencilRef(depth.value("stencil_reference",0u)); Resource* indices=nullptr;
        for(auto& r:bindings.resources) { auto type=layout::type(r.config); if(type=="vertex_buffer") { D3D12_VERTEX_BUFFER_VIEW view{r.gpu->GetGPUVirtualAddress(),UINT(r.bytes.size()),layout::stride(r.config)}; g.list->IASetVertexBuffers(r.config.at("register"),1,&view); } if(type=="index_buffer") indices=&r; }
        if(indices) { D3D12_INDEX_BUFFER_VIEW view{indices->gpu->GetGPUVirtualAddress(),UINT(indices->bytes.size()),indices->config.value("dtype","")=="uint16"?DXGI_FORMAT_R16_UINT:DXGI_FORMAT_R32_UINT}; g.list->IASetIndexBuffer(&view); }
        g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0); if(mesh) mesh_list->DispatchMesh(mesh_groups[0],mesh_groups[1],mesh_groups[2]); else if(indices) g.list->DrawIndexedInstanced(draw.at("index_count"),draw.value("instance_count",1u),0,0,0); else g.list->DrawInstanced(draw.at("vertex_count"),draw.value("instance_count",1u),0,0);
        D3D12_RESOURCE_BARRIER barrier{}; barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV; g.list->ResourceBarrier(1,&barrier);
        for(auto& c:colors) g.transition(c.image.Get(),D3D12_RESOURCE_STATE_RENDER_TARGET,count>1?D3D12_RESOURCE_STATE_RESOLVE_SOURCE:D3D12_RESOURCE_STATE_COPY_SOURCE); if(depth_image) g.transition(depth_image.Get(),D3D12_RESOURCE_STATE_DEPTH_WRITE,D3D12_RESOURCE_STATE_COPY_SOURCE);
        completed=true; g.list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1); g.list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,times.Get(),0); g.submit();
        UINT64* ticks=nullptr; D3D12_RANGE range{0,16}; check(times->Map(0,&range,reinterpret_cast<void**>(&ticks)),"Map draw timestamps"); double elapsed=double(ticks[1]-ticks[0])*1e6/double(g.frequency); times->Unmap(0,&emptyRange); if(sample>=0) measured.push_back(elapsed);
    }
    double resolve_ms=0; if(count>1) { auto start=Clock::now(); g.reset(); for(auto& c:colors) { g.list->ResolveSubresource(c.resolved.Get(),0,c.image.Get(),0,c.format); g.transition(c.resolved.Get(),D3D12_RESOURCE_STATE_RESOLVE_DEST,D3D12_RESOURCE_STATE_COPY_SOURCE); } g.submit(); resolve_ms=ms(start); }
    auto download_start=Clock::now(); g.reset(); for(auto& o:outputs) { D3D12_TEXTURE_COPY_LOCATION from{},to{}; from.pResource=o.image.Get(); from.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX; from.SubresourceIndex=o.plane; to.pResource=o.readback.Get(); to.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT; to.PlacedFootprint=o.footprint; g.list->CopyTextureRegion(&to,0,0,0,&from,nullptr); } g.submit();
    json output_paths=json::object();
    for(auto& o:outputs) { void* mapped=nullptr; D3D12_RANGE range{0,SIZE_T(o.size)}; check(o.readback->Map(0,&range,&mapped),"Map attachment readback"); std::vector<char> packed(size_t(o.row*extent[1])); for(UINT y=0;y<extent[1];++y) std::memcpy(packed.data()+y*o.row,static_cast<char*>(mapped)+o.footprint.Offset+UINT64(y)*o.footprint.Footprint.RowPitch,size_t(o.row)); o.readback->Unmap(0,&emptyRange); std::ofstream f(path(o.file),std::ios::binary); f.write(packed.data(),packed.size()); if(!f) throw std::runtime_error("Cannot write raster output"); output_paths[o.name]=o.file; }
    double target_ms=ms(download_start); auto downloaded=bindings.download(); output_paths.update(downloaded.at("outputs")); auto hardware=all[ai].info; hardware["timestamp_frequency_hz"]=g.frequency; hardware["debug_layer"]=p.value("debug",false);
    return {{"ok",true},{"hardware",hardware},{"samples_us",measured},{"outputs",output_paths},{"groups",mesh?json(mesh_groups):json::array()},{"threads",stage_threads.value(cfg.value("selected_stage","pixel"),json::array())},{"stage_threads",stage_threads},{"stage_interfaces",stage_interfaces},{"pipeline_creation_ms",pipeline_ms},{"upload_wall_ms",upload_ms},{"reset_wall_ms_total",reset_ms},{"resolve_wall_ms",resolve_ms},{"readback_wall_ms",target_ms+downloaded.at("readback_wall_ms").get<double>()},{"draw",draw},{"targets",targets},{"depth_stencil",depth},{"sample_count",count},{"measurement","one draw plus shader/color/depth write completion; reset/clear/upload/color resolve/readback excluded; resolve_wall_ms is CPU wall time, not GPU time"}};
}
