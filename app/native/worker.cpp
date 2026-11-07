// One-shot, vendor-neutral D3D12 compute worker. No UI, Python or Unreal linkage.
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <dxcapi.h>
#include <d3d12shader.h>
#include <wrl/client.h>
#include <json.hpp>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>
#include <chrono>
#include <sstream>
#include <iomanip>
#include <array>
#include <cstring>
#include <map>
using Microsoft::WRL::ComPtr;
using json = nlohmann::json;
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;
static const D3D12_RANGE emptyRange{0,0};
static double ms(Clock::time_point t) { return std::chrono::duration<double, std::milli>(Clock::now()-t).count(); }
static void check(HRESULT hr, const char* operation) {
    if (FAILED(hr)) { std::ostringstream s; s << operation << " HRESULT 0x" << std::hex << unsigned(hr); throw std::runtime_error(s.str()); }
}
static std::string utf8(const wchar_t* s) {
    int n=WideCharToMultiByte(CP_UTF8,0,s,-1,nullptr,0,nullptr,nullptr);
    std::string v(n,'\0'); WideCharToMultiByte(CP_UTF8,0,s,-1,v.data(),n,nullptr,nullptr); v.pop_back(); return v;
}
static fs::path path(const json& j) {
    auto text=j.get<std::string>();
    fs::path p(std::u8string(reinterpret_cast<const char8_t*>(text.data()),text.size()));
    auto native=p.wstring();
    // Windows' CRT otherwise rejects deeply nested persistent job workspaces.
    if(p.is_absolute() && native.rfind(L"\\\\?\\",0)!=0) {
        if(native.rfind(L"\\\\",0)==0) native=L"\\\\?\\UNC\\"+native.substr(2);
        else native=L"\\\\?\\"+native;
        return fs::path(native);
    }
    return p;
}
static std::vector<char> read(const fs::path& p) {
    std::ifstream f(p,std::ios::binary|std::ios::ate);
    if(!f) throw std::runtime_error("Cannot read " + p.string());
    auto n=f.tellg(); if(n<0 || n>512ll*1024*1024) throw std::runtime_error("Invalid buffer size");
    std::vector<char> bytes(static_cast<size_t>(n)); f.seekg(0); f.read(bytes.data(),n);
    if(!f) throw std::runtime_error("Incomplete file read"); return bytes;
}
struct Handle {
    HANDLE h=CreateEventW(nullptr,FALSE,FALSE,nullptr);
    Handle() { if(!h) throw std::runtime_error("CreateEvent failed"); }
    ~Handle(){ CloseHandle(h); }
};
struct Adapter { ComPtr<IDXGIAdapter1> adapter; json info; };
static std::vector<Adapter> adapters() {
    ComPtr<IDXGIFactory6> factory; check(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)),"CreateDXGIFactory2");
    std::vector<Adapter> result;
    for(UINT i=0;;++i) {
        ComPtr<IDXGIAdapter1> a;
        HRESULT h=factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&a));
        if(h==DXGI_ERROR_NOT_FOUND) break; check(h,"EnumAdapterByGpuPreference");
        DXGI_ADAPTER_DESC1 d{}; check(a->GetDesc1(&d),"GetDesc1");
        if(d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
        ComPtr<ID3D12Device> device;
        if(FAILED(D3D12CreateDevice(a.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)))) continue;
        LARGE_INTEGER driver{}; HRESULT dh=a->CheckInterfaceSupport(__uuidof(IDXGIDevice), &driver);
        std::ostringstream dv; if(SUCCEEDED(dh)) dv << HIWORD(driver.HighPart) << '.' << LOWORD(driver.HighPart) << '.' << HIWORD(driver.LowPart) << '.' << LOWORD(driver.LowPart);
        std::ostringstream luid; luid << std::hex << unsigned(d.AdapterLuid.HighPart) << ':' << d.AdapterLuid.LowPart;
        D3D12_FEATURE_DATA_D3D12_OPTIONS1 opts{};
        device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS1,&opts,sizeof(opts));
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_0};
        D3D12_FEATURE_DATA_ARCHITECTURE1 architecture{}; device->CheckFeatureSupport(D3D12_FEATURE_ARCHITECTURE1,&architecture,sizeof(architecture));
        D3D12_FEATURE_DATA_D3D12_OPTIONS4 numeric{}; device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS4,&numeric,sizeof(numeric));
        D3D12_FEATURE_DATA_D3D12_OPTIONS7 mesh{}; device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS7,&mesh,sizeof(mesh));
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 ray{}; device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&ray,sizeof(ray));
        // Probe conservatively on old Windows runtimes as well as recent drivers.
        for(int v=0x68;v>=0x60;--v) { sm.HighestShaderModel=static_cast<D3D_SHADER_MODEL>(v);
            if(SUCCEEDED(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm)))) break; }
        result.push_back({a,{{"index",result.size()},{"name",utf8(d.Description)},
            {"vendor_id",d.VendorId},{"device_id",d.DeviceId},{"subsystem_id",d.SubSysId},{"revision",d.Revision},
            {"luid",luid.str()},{"driver_version",SUCCEEDED(dh)?json(dv.str()):json(nullptr)},
            {"dedicated_memory_bytes",d.DedicatedVideoMemory},{"backend","d3d12"},
            {"shader_model",unsigned(sm.HighestShaderModel)},{"wave_ops",bool(opts.WaveOps)},
            {"wave_lane_min",opts.WaveLaneCountMin},{"wave_lane_max",opts.WaveLaneCountMax},
            {"device_type",architecture.UMA?"integrated_gpu":"discrete_gpu"},
            {"ray_tracing",{{"tier",unsigned(ray.RaytracingTier)},{"acceleration_structures",ray.RaytracingTier>=D3D12_RAYTRACING_TIER_1_0},{"ray_query",ray.RaytracingTier>=D3D12_RAYTRACING_TIER_1_1},{"ray_pipeline",ray.RaytracingTier>=D3D12_RAYTRACING_TIER_1_0}}},
            {"graphics_features",{{"vertex",true},{"pixel",true},{"geometry",true},{"hull",true},{"domain",true},{"mesh",mesh.MeshShaderTier!=D3D12_MESH_SHADER_TIER_NOT_SUPPORTED},{"amplification",mesh.MeshShaderTier!=D3D12_MESH_SHADER_TIER_NOT_SUPPORTED}}},
            {"mesh_limits",{{"tier",unsigned(mesh.MeshShaderTier)},{"max_group_invocations",128},{"max_group_count",{65535,65535,65535}},{"group_total_count_exclusive",4194304},{"max_mesh_shared_memory_bytes",28672},{"max_task_shared_memory_bytes",32768},{"max_payload_bytes",16384}}},
            {"numeric_features",{{"float16",bool(numeric.Native16BitShaderOpsSupported)},{"storage16",bool(numeric.Native16BitShaderOpsSupported)},{"int64",bool(opts.Int64ShaderOps)}}},
            {"software",false},{"worker_version","0.8.0"}}});
    }
    return result;
}
// Opt-in, D3D12 only: the orchestrator checks Windows developer mode first, since
// SetStablePowerState without it removes the device instead of failing cleanly.
static bool g_stable_power_state=false;
struct Gpu {
    ComPtr<ID3D12Device> device; ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator; ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence; Handle event; UINT64 tick=0, frequency=0;
    ComPtr<ID3D12InfoQueue> info_queue;
    explicit Gpu(IDXGIAdapter1* a, bool debug) {
        if(debug){ ComPtr<ID3D12Debug> d; check(D3D12GetDebugInterface(IID_PPV_ARGS(&d)),"D3D12 debug layer unavailable"); d->EnableDebugLayer(); }
        check(D3D12CreateDevice(a,D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)),"D3D12CreateDevice");
        if(g_stable_power_state) check(device->SetStablePowerState(TRUE),"SetStablePowerState (requires Windows developer mode)");
        if(debug) check(device.As(&info_queue),"D3D12 debug info queue");
        D3D12_COMMAND_QUEUE_DESC q{}; q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        check(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"CreateCommandQueue");
        check(queue->GetTimestampFrequency(&frequency),"GetTimestampFrequency");
        check(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)),"CreateCommandAllocator");
        check(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&list)),"CreateCommandList");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"CreateFence");
    }
    void submit() {
        check(list->Close(),"Close command list"); ID3D12CommandList* lists[]={list.Get()}; queue->ExecuteCommandLists(1,lists);
        check(queue->Signal(fence.Get(),++tick),"Signal");
        check(fence->SetEventOnCompletion(tick,event.h),"SetEventOnCompletion");
        if(WaitForSingleObject(event.h,15000)!=WAIT_OBJECT_0) throw std::runtime_error("GPU fence timeout (15s)");
        check(device->GetDeviceRemovedReason(),"GPU device removed");
        if(info_queue) {
            for(UINT64 i=0;i<info_queue->GetNumStoredMessages();++i) {
                SIZE_T size=0; check(info_queue->GetMessage(i,nullptr,&size),"Get debug message size"); std::vector<char> bytes(size); auto* message=reinterpret_cast<D3D12_MESSAGE*>(bytes.data()); check(info_queue->GetMessage(i,message,&size),"Get debug message");
                if(message->Severity==D3D12_MESSAGE_SEVERITY_ERROR||message->Severity==D3D12_MESSAGE_SEVERITY_CORRUPTION) throw std::runtime_error(std::string("D3D12 validation: ")+message->pDescription);
            }
            info_queue->ClearStoredMessages();
        }
    }
    void reset() { check(allocator->Reset(),"Allocator Reset"); check(list->Reset(allocator.Get(),nullptr),"Command list Reset"); }
    ComPtr<ID3D12Resource> buffer(UINT64 n,D3D12_HEAP_TYPE heap,D3D12_RESOURCE_STATES state,bool uav=false) {
        D3D12_HEAP_PROPERTIES hp{}; hp.Type=heap;
        D3D12_RESOURCE_DESC d{}; d.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; d.Width=n; d.Height=1;
        d.DepthOrArraySize=1; d.MipLevels=1; d.SampleDesc.Count=1; d.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        d.Flags=uav?D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS:D3D12_RESOURCE_FLAG_NONE;
        ComPtr<ID3D12Resource> r; check(device->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&d,state,nullptr,IID_PPV_ARGS(&r)),"CreateCommittedResource"); return r;
    }
    void transition(ID3D12Resource* r,D3D12_RESOURCE_STATES before,D3D12_RESOURCE_STATES after) {
        D3D12_RESOURCE_BARRIER b{}; b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION; b.Transition.pResource=r;
        b.Transition.StateBefore=before; b.Transition.StateAfter=after; b.Transition.Subresource=D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES;
        list->ResourceBarrier(1,&b);
    }
};
#include "d3d_resources.hpp"
#include "d3d_reflection.hpp"
#include "d3d_graphics.hpp"
#include "d3d_compute.hpp"
#include "d3d_ray_pipeline.hpp"
static json run_selected(const json& p) {
    if(p.contains("pipeline")&&p.at("pipeline").value("type","")=="graphics") return run_graphics(p);
    if(p.contains("pipeline")&&p.at("pipeline").value("type","")=="raytracing") return run_ray_pipeline(p);
    return run_compute(p);
}
static json run(const json& p) {
    g_stable_power_state=p.value("stable_power_state",false);
    json result=run_selected(p);
    if(g_stable_power_state && result.value("ok",false)) result["stable_power_state"]=true;
    return result;
}
// D3D12's Map/Unmap range has to outlive the call, including timestamp readback.
int wmain(int argc,wchar_t** argv) {
    try {
        if(argc==2 && std::wstring(argv[1])==L"--probe") {
            json items=json::array(); for(auto& a:adapters()) items.push_back(a.info);
            std::cout << json({{"ok",true},{"adapters",items}}).dump() << std::endl;
        } else {
            json request; std::cin >> request;
            std::cout << run(request.at("parameters")).dump() << std::endl;
        }
        return 0;
    } catch(const std::exception& e) {
        std::cout << json({{"ok",false},{"error",e.what()}}).dump() << std::endl; return 0;
    }
}
