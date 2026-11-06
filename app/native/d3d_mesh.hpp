#pragma once
// Stream subobjects follow the pointer-aligned D3D12 pipeline-state stream ABI.
#pragma warning(push)
#pragma warning(disable:4324) // Required pointer alignment adds trailing ABI padding.
template<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE Kind,class Value>
struct alignas(void*) StreamObject { D3D12_PIPELINE_STATE_SUBOBJECT_TYPE kind=Kind; Value value{}; };
#pragma warning(pop)
static void create_mesh_pipeline(Gpu& g,const D3D12_GRAPHICS_PIPELINE_STATE_DESC& pd,const std::map<std::string,std::vector<char>>& stages,ComPtr<ID3D12PipelineState>& result) {
    struct Stream {
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_ROOT_SIGNATURE,ID3D12RootSignature*> root;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_AS,D3D12_SHADER_BYTECODE> amplification;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_MS,D3D12_SHADER_BYTECODE> mesh;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_PS,D3D12_SHADER_BYTECODE> pixel;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_BLEND,D3D12_BLEND_DESC> blend;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_SAMPLE_MASK,UINT> mask;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RASTERIZER,D3D12_RASTERIZER_DESC> raster;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL,D3D12_DEPTH_STENCIL_DESC> depth;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_PRIMITIVE_TOPOLOGY,D3D12_PRIMITIVE_TOPOLOGY_TYPE> topology;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_RENDER_TARGET_FORMATS,D3D12_RT_FORMAT_ARRAY> targets;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_DEPTH_STENCIL_FORMAT,DXGI_FORMAT> depth_format;
        StreamObject<D3D12_PIPELINE_STATE_SUBOBJECT_TYPE_SAMPLE_DESC,DXGI_SAMPLE_DESC> samples;
    } stream;
    auto bytecode=[&](const std::string& name)->D3D12_SHADER_BYTECODE { if(!stages.contains(name)) return {}; auto& bytes=stages.at(name); return {bytes.data(),bytes.size()}; };
    stream.root.value=pd.pRootSignature; stream.amplification.value=bytecode("amplification"); stream.mesh.value=bytecode("mesh"); stream.pixel.value=bytecode("pixel");
    stream.blend.value=pd.BlendState; stream.mask.value=pd.SampleMask; stream.raster.value=pd.RasterizerState; stream.depth.value=pd.DepthStencilState; stream.topology.value=pd.PrimitiveTopologyType;
    stream.targets.value.NumRenderTargets=pd.NumRenderTargets; for(UINT i=0;i<pd.NumRenderTargets;++i) stream.targets.value.RTFormats[i]=pd.RTVFormats[i]; stream.depth_format.value=pd.DSVFormat; stream.samples.value=pd.SampleDesc;
    ComPtr<ID3D12Device2> device; check(g.device.As(&device),"Mesh pipeline requires ID3D12Device2"); D3D12_PIPELINE_STATE_STREAM_DESC desc{sizeof(stream),&stream}; check(device->CreatePipelineState(&desc,IID_PPV_ARGS(&result)),"Create mesh pipeline");
}
