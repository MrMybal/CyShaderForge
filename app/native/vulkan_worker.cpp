// One-shot Vulkan 1.2 compute worker. The parent owns deadlines and cancellation.
#include "vulkan_loader.hpp"
#include <spirv_reflect.h>
#include <json.hpp>
#include <array>
#include <algorithm>
#include <chrono>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <functional>
#include <iostream>
#include <set>
#include <sstream>
#include <vector>
#include <unordered_map>
#include <map>
#include "resource_layout.hpp"
using json=nlohmann::json;
namespace fs=std::filesystem;
using Clock=std::chrono::steady_clock;
static double ms(Clock::time_point t) { return std::chrono::duration<double,std::milli>(Clock::now()-t).count(); }
struct VkFailure:std::runtime_error {
    VkResult result;
    VkFailure(const char* operation,VkResult r):std::runtime_error(std::string(operation)+" VkResult "+std::to_string(r)),result(r){}
};
static void check(VkResult r,const char* operation) { if(r!=VK_SUCCESS) throw VkFailure(operation,r); }
static fs::path path(const json& j) {
    auto s=j.get<std::string>(); fs::path p(std::u8string(reinterpret_cast<const char8_t*>(s.data()),s.size()));
#ifdef _WIN32
    auto native=p.wstring();
    if(p.is_absolute() && native.rfind(L"\\\\?\\",0)!=0) {
        return fs::path(native.rfind(L"\\\\",0)==0?L"\\\\?\\UNC\\"+native.substr(2):L"\\\\?\\"+native);
    }
#endif
    return p;
}
static std::vector<char> read(const fs::path& p) {
    std::ifstream f(p,std::ios::binary|std::ios::ate);
    if(!f) throw std::runtime_error("Cannot read input file");
    auto n=f.tellg(); if(n<=0||n>512ll*1024*1024) throw std::runtime_error("Invalid input byte length");
    std::vector<char> bytes(static_cast<size_t>(n)); f.seekg(0); f.read(bytes.data(),n);
    if(!f) throw std::runtime_error("Incomplete input read"); return bytes;
}
static std::string version(uint32_t v) { return std::to_string(VK_VERSION_MAJOR(v))+"."+std::to_string(VK_VERSION_MINOR(v))+"."+std::to_string(VK_VERSION_PATCH(v)); }
static std::string hex(const uint8_t* data,size_t n) {
    std::ostringstream s; for(size_t i=0;i<n;++i) s<<std::hex<<std::setfill('0')<<std::setw(2)<<unsigned(data[i]); return s.str();
}
static const char* device_kind(VkPhysicalDeviceType t) {
    switch(t) { case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU:return "integrated_gpu";
        case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU:return "discrete_gpu"; default:return "unsupported"; }
}
struct Physical {
    VkPhysicalDevice handle{}; VkPhysicalDeviceProperties properties{}; VkPhysicalDeviceFeatures features{};
    VkPhysicalDeviceMemoryProperties memory{}; VkPhysicalDeviceSubgroupProperties subgroup{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
    VkPhysicalDeviceFloatControlsProperties floats{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FLOAT_CONTROLS_PROPERTIES};
    VkPhysicalDevice16BitStorageFeatures storage16{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_16BIT_STORAGE_FEATURES};
    VkPhysicalDeviceShaderFloat16Int8Features arithmetic16{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FLOAT16_INT8_FEATURES};
    VkPhysicalDevice8BitStorageFeatures storage8{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_8BIT_STORAGE_FEATURES};
    VkPhysicalDeviceScalarBlockLayoutFeatures scalar_layout{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SCALAR_BLOCK_LAYOUT_FEATURES};
    VkPhysicalDeviceMeshShaderFeaturesEXT mesh{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_FEATURES_EXT};
    VkPhysicalDeviceMeshShaderPropertiesEXT mesh_props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_PROPERTIES_EXT};
    bool mesh_extension=false,executable_extension=false;
    VkPhysicalDevicePipelineExecutablePropertiesFeaturesKHR executable{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PIPELINE_EXECUTABLE_PROPERTIES_FEATURES_KHR};
    bool acceleration_extension=false,ray_query_extension=false,ray_pipeline_extension=false,deferred_extension=false;
    VkPhysicalDeviceBufferDeviceAddressFeatures bda{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES};
    VkPhysicalDeviceAccelerationStructureFeaturesKHR acceleration{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
    VkPhysicalDeviceRayQueryFeaturesKHR ray_query{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
    VkPhysicalDeviceRayTracingPipelineFeaturesKHR ray_pipeline{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
    VkPhysicalDeviceAccelerationStructurePropertiesKHR acceleration_props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR};
    VkPhysicalDeviceVulkanMemoryModelFeatures memory_model{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_MEMORY_MODEL_FEATURES};
    VkPhysicalDeviceRayTracingPipelinePropertiesKHR ray_props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_PROPERTIES_KHR};
    uint32_t queue_family=0,valid_bits=0; json info;
};
struct Buffer { VkBuffer handle{}; VkDeviceMemory memory{}; VkDeviceSize size=0,allocation_size=0; VkMemoryPropertyFlags flags=0; };
struct Image { VkImage handle{}; VkDeviceMemory memory{}; VkImageView view{}; };
struct Session {
    VkInstance instance{}; VkDevice device{}; VkQueue queue{};
    VkCommandPool command_pool{}; VkCommandBuffer command{}; VkFence fence{};
    VkQueryPool queries{}; VkShaderModule module{}; VkDescriptorSetLayout set_layout{};
    VkDescriptorPool descriptor_pool{}; VkPipelineLayout pipeline_layout{}; VkPipeline pipeline{};
    VkDebugUtilsMessengerEXT messenger{}; PFN_vkDestroyDebugUtilsMessengerEXT destroy_messenger=nullptr;
    std::deque<Buffer> allocations; Physical physical;
    std::deque<Image> images; std::vector<VkSampler> samplers; std::vector<VkBufferView> buffer_views;
    std::vector<VkDescriptorSetLayout> set_layouts;
    std::vector<VkPipeline> pipelines;
    std::vector<VkAccelerationStructureKHR> acceleration_structures;
    std::vector<VkShaderModule> modules; VkRenderPass render_pass{}; VkFramebuffer framebuffer{};
    bool debug=false,abandoned=false; uint32_t loader_version=0;
    json available_layers=json::array(); std::vector<std::string> validation_errors;
    static VKAPI_ATTR VkBool32 VKAPI_CALL debug_callback(VkDebugUtilsMessageSeverityFlagBitsEXT severity,VkDebugUtilsMessageTypeFlagsEXT,const VkDebugUtilsMessengerCallbackDataEXT* data,void* user) {
        auto* self=static_cast<Session*>(user);
        if(severity&VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT) {
            if(self->validation_errors.size()<64) self->validation_errors.push_back(std::string(data->pMessage?data->pMessage:"Vulkan validation error").substr(0,4096));
        }
        return VK_FALSE;
    }
    explicit Session(bool validation=false):debug(validation) {
        load_vulkan(); check(vkEnumerateInstanceVersion(&loader_version),"vkEnumerateInstanceVersion");
        if(loader_version<VK_API_VERSION_1_2) throw std::runtime_error("Vulkan 1.2 or newer is required");
        uint32_t count=0; check(vkEnumerateInstanceLayerProperties(&count,nullptr),"Enumerate layers");
        std::vector<VkLayerProperties> layers(count); check(vkEnumerateInstanceLayerProperties(&count,layers.data()),"Enumerate layers");
        bool has_validation=false; for(auto& l:layers) { available_layers.push_back(l.layerName); if(!strcmp(l.layerName,"VK_LAYER_KHRONOS_validation")) has_validation=true; }
        if(debug&&!has_validation) throw std::runtime_error("VK_LAYER_KHRONOS_validation unavailable; install/configure validation layers or run without --debug");
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO}; app.pApplicationName="CyShaderForge"; app.applicationVersion=VK_MAKE_VERSION(0,8,0); app.pEngineName="CyShaderForge"; app.apiVersion=VK_API_VERSION_1_2;
        const char* layer="VK_LAYER_KHRONOS_validation"; const char* extension=VK_EXT_DEBUG_UTILS_EXTENSION_NAME;
        VkDebugUtilsMessengerCreateInfoEXT dm{VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT};
        dm.messageSeverity=VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT; dm.messageType=VK_DEBUG_UTILS_MESSAGE_TYPE_GENERAL_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT|VK_DEBUG_UTILS_MESSAGE_TYPE_PERFORMANCE_BIT_EXT;
        dm.pfnUserCallback=debug_callback; dm.pUserData=this;
        VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO}; ci.pApplicationInfo=&app;
        if(debug) { ci.enabledLayerCount=1; ci.ppEnabledLayerNames=&layer; ci.enabledExtensionCount=1; ci.ppEnabledExtensionNames=&extension; ci.pNext=&dm; }
        check(vkCreateInstance(&ci,nullptr,&instance),"vkCreateInstance"); load_instance(instance);
        if(debug) {
            auto create=reinterpret_cast<PFN_vkCreateDebugUtilsMessengerEXT>(vkGetInstanceProcAddr(instance,"vkCreateDebugUtilsMessengerEXT"));
            destroy_messenger=reinterpret_cast<PFN_vkDestroyDebugUtilsMessengerEXT>(vkGetInstanceProcAddr(instance,"vkDestroyDebugUtilsMessengerEXT"));
            if(!create||!destroy_messenger) throw std::runtime_error("Vulkan debug utils unavailable");
            check(create(instance,&dm,nullptr,&messenger),"Create debug messenger");
        }
    }
    ~Session() {
        // On fence timeout/device loss, let process teardown own driver cleanup. Never
        // destroy pending resources or enter an unbounded vkDeviceWaitIdle here.
        if(abandoned) return;
        if(device) {
            if(pipeline) vkDestroyPipeline(device,pipeline,nullptr);
            for(auto value:pipelines) vkDestroyPipeline(device,value,nullptr);
            for(auto value:acceleration_structures) vkDestroyAccelerationStructureKHR(device,value,nullptr);
            if(framebuffer) vkDestroyFramebuffer(device,framebuffer,nullptr);
            if(render_pass) vkDestroyRenderPass(device,render_pass,nullptr);
            if(pipeline_layout) vkDestroyPipelineLayout(device,pipeline_layout,nullptr);
            if(descriptor_pool) vkDestroyDescriptorPool(device,descriptor_pool,nullptr);
            if(set_layout) vkDestroyDescriptorSetLayout(device,set_layout,nullptr);
            for(auto layout:set_layouts) vkDestroyDescriptorSetLayout(device,layout,nullptr);
            if(module) vkDestroyShaderModule(device,module,nullptr);
            for(auto shader:modules) vkDestroyShaderModule(device,shader,nullptr);
            if(queries) vkDestroyQueryPool(device,queries,nullptr);
            if(fence) vkDestroyFence(device,fence,nullptr);
            if(command_pool) vkDestroyCommandPool(device,command_pool,nullptr);
            for(auto sampler:samplers) vkDestroySampler(device,sampler,nullptr);
            for(auto view:buffer_views) vkDestroyBufferView(device,view,nullptr);
            for(auto& image:images) { if(image.view) vkDestroyImageView(device,image.view,nullptr); if(image.handle) vkDestroyImage(device,image.handle,nullptr); if(image.memory) vkFreeMemory(device,image.memory,nullptr); }
            for(auto& b:allocations) { if(b.handle) vkDestroyBuffer(device,b.handle,nullptr); if(b.memory) vkFreeMemory(device,b.memory,nullptr); }
            vkDestroyDevice(device,nullptr);
        }
        if(messenger&&destroy_messenger) destroy_messenger(instance,messenger,nullptr);
        if(instance) vkDestroyInstance(instance,nullptr);
    }
    std::vector<Physical> devices() {
        uint32_t n=0; check(vkEnumeratePhysicalDevices(instance,&n,nullptr),"Enumerate physical devices");
        std::vector<VkPhysicalDevice> handles(n); check(vkEnumeratePhysicalDevices(instance,&n,handles.data()),"Enumerate physical devices");
        std::vector<Physical> result;
        for(auto handle:handles) {
            Physical p; p.handle=handle;
            uint32_t extension_count=0; check(vkEnumerateDeviceExtensionProperties(handle,nullptr,&extension_count,nullptr),"Count device extensions");
            std::vector<VkExtensionProperties> extensions(extension_count); check(vkEnumerateDeviceExtensionProperties(handle,nullptr,&extension_count,extensions.data()),"Device extensions");
            for(auto& extension:extensions) {
                if(!strcmp(extension.extensionName,VK_EXT_MESH_SHADER_EXTENSION_NAME)) p.mesh_extension=true;
                if(!strcmp(extension.extensionName,VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME)) p.acceleration_extension=true;
                if(!strcmp(extension.extensionName,VK_KHR_RAY_QUERY_EXTENSION_NAME)) p.ray_query_extension=true;
                if(!strcmp(extension.extensionName,VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME)) p.ray_pipeline_extension=true;
                if(!strcmp(extension.extensionName,VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME)) p.deferred_extension=true;
                if(!strcmp(extension.extensionName,VK_KHR_PIPELINE_EXECUTABLE_PROPERTIES_EXTENSION_NAME)) p.executable_extension=true;
            }
            VkPhysicalDeviceDriverProperties driver{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
            VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
            VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
            props.pNext=&driver; driver.pNext=&id; id.pNext=&p.subgroup; p.subgroup.pNext=&p.floats;
            if(p.mesh_extension) p.floats.pNext=&p.mesh_props;
            if(p.acceleration_extension) { p.acceleration_props.pNext=props.pNext; props.pNext=&p.acceleration_props; }
            if(p.ray_pipeline_extension) { p.ray_props.pNext=props.pNext; props.pNext=&p.ray_props; }
            vkGetPhysicalDeviceProperties2(handle,&props); p.properties=props.properties;
            if(props.properties.apiVersion<VK_API_VERSION_1_2) continue;
            if(props.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU&&props.properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) continue;
            uint32_t nq=0; vkGetPhysicalDeviceQueueFamilyProperties(handle,&nq,nullptr);
            std::vector<VkQueueFamilyProperties> families(nq); vkGetPhysicalDeviceQueueFamilyProperties(handle,&nq,families.data());
            int chosen=-1;
            for(uint32_t i=0;i<nq;++i) if((families[i].queueFlags&VK_QUEUE_COMPUTE_BIT)&&families[i].timestampValidBits&&families[i].queueCount) {
                if(chosen<0) chosen=static_cast<int>(i);
                if(families[i].queueFlags&VK_QUEUE_GRAPHICS_BIT) { chosen=static_cast<int>(i); break; }
            }
            if(chosen<0) continue;
            p.queue_family=uint32_t(chosen); p.valid_bits=families[chosen].timestampValidBits;
            VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2}; f.pNext=&p.storage16; p.storage16.pNext=&p.arithmetic16; p.arithmetic16.pNext=&p.storage8; p.storage8.pNext=&p.scalar_layout;
            if(p.mesh_extension) p.scalar_layout.pNext=&p.mesh;
            p.bda.pNext=f.pNext; f.pNext=&p.bda;
            if(p.acceleration_extension) { p.acceleration.pNext=f.pNext; f.pNext=&p.acceleration; }
            if(p.ray_query_extension) { p.ray_query.pNext=f.pNext; f.pNext=&p.ray_query; }
            if(p.ray_pipeline_extension) { p.ray_pipeline.pNext=f.pNext; f.pNext=&p.ray_pipeline; }
            p.memory_model.pNext=f.pNext; f.pNext=&p.memory_model;
            if(p.executable_extension) { p.executable.pNext=f.pNext; f.pNext=&p.executable; }
            vkGetPhysicalDeviceFeatures2(handle,&f); p.features=f.features; vkGetPhysicalDeviceMemoryProperties(handle,&p.memory);
            VkDeviceSize local_bytes=0;
            for(uint32_t i=0;i<p.memory.memoryHeapCount;++i) if(p.memory.memoryHeaps[i].flags&VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) local_bytes+=p.memory.memoryHeaps[i].size;
            const auto& limits=p.properties.limits;
            p.info={{"index",result.size()},{"backend","vulkan"},{"name",p.properties.deviceName},{"vendor_id",p.properties.vendorID},{"device_id",p.properties.deviceID},
                {"device_type",device_kind(p.properties.deviceType)},{"software",false},{"device_uuid",hex(id.deviceUUID,VK_UUID_SIZE)},{"driver_uuid",hex(id.driverUUID,VK_UUID_SIZE)},
                {"device_luid",id.deviceLUIDValid?json(hex(id.deviceLUID,VK_LUID_SIZE)):json(nullptr)},
                {"driver_id",uint32_t(driver.driverID)},{"driver_name",driver.driverName},{"driver_version",driver.driverInfo},{"driver_version_raw",p.properties.driverVersion},
                {"api_version",version(p.properties.apiVersion)},{"loader_api_version",version(loader_version)},{"device_local_heap_bytes",local_bytes},
                {"queue_family",p.queue_family},{"queue_flags",families[chosen].queueFlags},{"timestamp_valid_bits",p.valid_bits},{"timestamp_period_ns",limits.timestampPeriod},
                {"max_compute_group_size",{limits.maxComputeWorkGroupSize[0],limits.maxComputeWorkGroupSize[1],limits.maxComputeWorkGroupSize[2]}},
                {"max_compute_group_count",{limits.maxComputeWorkGroupCount[0],limits.maxComputeWorkGroupCount[1],limits.maxComputeWorkGroupCount[2]}},
                {"max_compute_invocations",limits.maxComputeWorkGroupInvocations},{"max_shared_memory_bytes",limits.maxComputeSharedMemorySize},
                {"max_storage_buffer_bytes",limits.maxStorageBufferRange},{"subgroup_size",p.subgroup.subgroupSize},{"subgroup_operations",p.subgroup.supportedOperations},
                {"wave_ops",bool(p.subgroup.supportedStages&VK_SHADER_STAGE_COMPUTE_BIT)},{"shader_float64",bool(p.features.shaderFloat64)},
                {"shader_int64",bool(p.features.shaderInt64)},{"shader_int16",bool(p.features.shaderInt16)},{"robust_buffer_access",bool(p.features.robustBufferAccess)},
                {"float_controls",{{"signed_zero_inf_nan_preserve",{bool(p.floats.shaderSignedZeroInfNanPreserveFloat16),bool(p.floats.shaderSignedZeroInfNanPreserveFloat32),bool(p.floats.shaderSignedZeroInfNanPreserveFloat64)}},
                    {"denorm_preserve",{bool(p.floats.shaderDenormPreserveFloat16),bool(p.floats.shaderDenormPreserveFloat32),bool(p.floats.shaderDenormPreserveFloat64)}},
                    {"denorm_flush_to_zero",{bool(p.floats.shaderDenormFlushToZeroFloat16),bool(p.floats.shaderDenormFlushToZeroFloat32),bool(p.floats.shaderDenormFlushToZeroFloat64)}},
                    {"rounding_rte",{bool(p.floats.shaderRoundingModeRTEFloat16),bool(p.floats.shaderRoundingModeRTEFloat32),bool(p.floats.shaderRoundingModeRTEFloat64)}},
                    {"rounding_rtz",{bool(p.floats.shaderRoundingModeRTZFloat16),bool(p.floats.shaderRoundingModeRTZFloat32),bool(p.floats.shaderRoundingModeRTZFloat64)}}}},
                {"worker_version","0.8.0"}};
            p.info["graphics_features"]={{"vertex",true},{"pixel",true},{"geometry",bool(p.features.geometryShader)},{"hull",bool(p.features.tessellationShader)},{"domain",bool(p.features.tessellationShader)},
                {"vertex_storage_writes",bool(p.features.vertexPipelineStoresAndAtomics)},{"pixel_storage_writes",bool(p.features.fragmentStoresAndAtomics)}};
            bool as_available=p.acceleration_extension&&p.deferred_extension&&p.acceleration.accelerationStructure&&p.bda.bufferDeviceAddress;
            p.info["ray_tracing"]={{"acceleration_structures",as_available},{"ray_query",as_available&&p.ray_query_extension&&bool(p.ray_query.rayQuery)},
                {"ray_pipeline",as_available&&p.ray_pipeline_extension&&bool(p.ray_pipeline.rayTracingPipeline)},
                {"scratch_alignment",p.acceleration_props.minAccelerationStructureScratchOffsetAlignment},{"max_geometry_count",p.acceleration_props.maxGeometryCount},
                {"max_instance_count",p.acceleration_props.maxInstanceCount},{"max_primitive_count",p.acceleration_props.maxPrimitiveCount},
                {"max_recursion",p.ray_props.maxRayRecursionDepth},{"max_dispatch_invocations",p.ray_props.maxRayDispatchInvocationCount},
                {"handle_bytes",p.ray_props.shaderGroupHandleSize},{"handle_alignment",p.ray_props.shaderGroupHandleAlignment},{"table_alignment",p.ray_props.shaderGroupBaseAlignment},{"max_record_stride",p.ray_props.maxShaderGroupStride},{"max_attribute_bytes",p.ray_props.maxRayHitAttributeSize}};
            p.info["numeric_features"]={{"float16",bool(p.arithmetic16.shaderFloat16)},{"int8",bool(p.arithmetic16.shaderInt8)},{"storage16",bool(p.storage16.storageBuffer16BitAccess)},{"uniform_storage16",bool(p.storage16.uniformAndStorageBuffer16BitAccess)},
                {"storage8",bool(p.storage8.storageBuffer8BitAccess)},{"uniform_storage8",bool(p.storage8.uniformAndStorageBuffer8BitAccess)},{"scalar_block_layout",bool(p.scalar_layout.scalarBlockLayout)},{"vulkan_memory_model",bool(p.memory_model.vulkanMemoryModel)},{"vulkan_memory_model_device_scope",bool(p.memory_model.vulkanMemoryModelDeviceScope)}};
            // Driver statistics of compiled pipelines (registers, instructions) when the driver exposes them.
            p.info["pipeline_statistics"]=p.executable_extension&&p.executable.pipelineExecutableInfo;
            p.info["graphics_features"]["mesh"]=bool(p.mesh.meshShader); p.info["graphics_features"]["amplification"]=bool(p.mesh.taskShader);
            auto& m=p.mesh_props;
            p.info["mesh_limits"]={{"extension",p.mesh_extension},{"max_task_group_count",{m.maxTaskWorkGroupCount[0],m.maxTaskWorkGroupCount[1],m.maxTaskWorkGroupCount[2]}},{"max_task_group_total_count",m.maxTaskWorkGroupTotalCount},
                {"max_mesh_group_count",{m.maxMeshWorkGroupCount[0],m.maxMeshWorkGroupCount[1],m.maxMeshWorkGroupCount[2]}},{"max_mesh_group_total_count",m.maxMeshWorkGroupTotalCount},
                {"max_task_group_size",{m.maxTaskWorkGroupSize[0],m.maxTaskWorkGroupSize[1],m.maxTaskWorkGroupSize[2]}},{"max_mesh_group_size",{m.maxMeshWorkGroupSize[0],m.maxMeshWorkGroupSize[1],m.maxMeshWorkGroupSize[2]}},
                {"max_task_group_invocations",m.maxTaskWorkGroupInvocations},{"max_mesh_group_invocations",m.maxMeshWorkGroupInvocations},{"max_task_shared_memory_bytes",m.maxTaskSharedMemorySize},{"max_mesh_shared_memory_bytes",m.maxMeshSharedMemorySize},
                {"max_payload_bytes",m.maxTaskPayloadSize},{"max_payload_shared_bytes",m.maxTaskPayloadAndSharedMemorySize},{"max_mesh_payload_shared_bytes",m.maxMeshPayloadAndSharedMemorySize},
                {"max_mesh_output_vertices",m.maxMeshOutputVertices},{"max_mesh_output_primitives",m.maxMeshOutputPrimitives},{"max_mesh_output_bytes",m.maxMeshOutputMemorySize},{"max_mesh_payload_output_bytes",m.maxMeshPayloadAndOutputMemorySize},
                {"max_mesh_output_components",m.maxMeshOutputComponents},{"output_vertex_granularity",m.meshOutputPerVertexGranularity},{"output_primitive_granularity",m.meshOutputPerPrimitiveGranularity}};
            // Do not retain a pNext pointing into a temporary stack frame.
            p.subgroup.pNext=nullptr; p.floats.pNext=nullptr; p.storage16.pNext=nullptr; p.arithmetic16.pNext=nullptr; p.storage8.pNext=nullptr; p.scalar_layout.pNext=nullptr; p.executable.pNext=nullptr; result.push_back(p);
        }
        return result;
    }
    void open(size_t index) {
        auto list=devices(); if(index>=list.size()) throw std::runtime_error("Requested Vulkan hardware adapter unavailable (no software fallback)");
        physical=list[index]; float priority=1;
        VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO}; qi.queueFamilyIndex=physical.queue_family; qi.queueCount=1; qi.pQueuePriorities=&priority;
        VkPhysicalDeviceFeatures features{}; features.robustBufferAccess=physical.features.robustBufferAccess;
        features.shaderFloat64=physical.features.shaderFloat64; features.shaderInt64=physical.features.shaderInt64; features.shaderInt16=physical.features.shaderInt16;
        features.shaderStorageImageReadWithoutFormat=physical.features.shaderStorageImageReadWithoutFormat;
        features.shaderStorageImageWriteWithoutFormat=physical.features.shaderStorageImageWriteWithoutFormat;
        features.shaderStorageImageExtendedFormats=physical.features.shaderStorageImageExtendedFormats; features.imageCubeArray=physical.features.imageCubeArray;
        features.geometryShader=physical.features.geometryShader; features.tessellationShader=physical.features.tessellationShader;
        features.vertexPipelineStoresAndAtomics=physical.features.vertexPipelineStoresAndAtomics; features.fragmentStoresAndAtomics=physical.features.fragmentStoresAndAtomics;
        features.shaderClipDistance=physical.features.shaderClipDistance; features.shaderCullDistance=physical.features.shaderCullDistance;
        features.shaderTessellationAndGeometryPointSize=physical.features.shaderTessellationAndGeometryPointSize;
        features.independentBlend=physical.features.independentBlend;
        features.shaderUniformBufferArrayDynamicIndexing=physical.features.shaderUniformBufferArrayDynamicIndexing;
        features.shaderStorageBufferArrayDynamicIndexing=physical.features.shaderStorageBufferArrayDynamicIndexing;
        features.shaderSampledImageArrayDynamicIndexing=physical.features.shaderSampledImageArrayDynamicIndexing;
        features.shaderStorageImageArrayDynamicIndexing=physical.features.shaderStorageImageArrayDynamicIndexing;
        VkDeviceCreateInfo ci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO}; ci.queueCreateInfoCount=1; ci.pQueueCreateInfos=&qi; ci.pEnabledFeatures=&features;
        auto storage16=physical.storage16; auto arithmetic16=physical.arithmetic16; auto storage8=physical.storage8;
        storage16.storageInputOutput16=VK_FALSE; storage16.storagePushConstant16=VK_FALSE; storage8.storagePushConstant8=VK_FALSE;
        auto scalar_layout=physical.scalar_layout;
        scalar_layout.pNext=nullptr;
        ci.pNext=&storage16; storage16.pNext=&arithmetic16; arithmetic16.pNext=&storage8; storage8.pNext=&scalar_layout;
        VkPhysicalDeviceMeshShaderFeaturesEXT mesh{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MESH_SHADER_FEATURES_EXT}; std::vector<const char*> extensions;
        if(physical.mesh_extension&&physical.mesh.meshShader) {
            mesh.meshShader=VK_TRUE; mesh.taskShader=physical.mesh.taskShader; scalar_layout.pNext=&mesh; extensions.push_back(VK_EXT_MESH_SHADER_EXTENSION_NAME);
        }
        VkPhysicalDeviceBufferDeviceAddressFeatures bda{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR acceleration{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
        VkPhysicalDeviceRayQueryFeaturesKHR ray_query{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR};
        VkPhysicalDeviceRayTracingPipelineFeaturesKHR ray_pipeline{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
        auto attach=[&](auto& feature) { feature.pNext=const_cast<void*>(ci.pNext); ci.pNext=&feature; };
        auto memory_model=physical.memory_model; attach(memory_model);
        if(physical.info.at("ray_tracing").at("acceleration_structures").get<bool>()) {
            bda.bufferDeviceAddress=VK_TRUE; acceleration.accelerationStructure=VK_TRUE; attach(bda); attach(acceleration);
            extensions.insert(extensions.end(),{VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME});
        }
        if(physical.info.at("ray_tracing").at("ray_query").get<bool>()) { ray_query.rayQuery=VK_TRUE; attach(ray_query); extensions.push_back(VK_KHR_RAY_QUERY_EXTENSION_NAME); }
        if(physical.info.at("ray_tracing").at("ray_pipeline").get<bool>()) { ray_pipeline.rayTracingPipeline=VK_TRUE; attach(ray_pipeline); extensions.push_back(VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME); }
        ci.enabledExtensionCount=uint32_t(extensions.size()); ci.ppEnabledExtensionNames=extensions.data();
        check(vkCreateDevice(physical.handle,&ci,nullptr,&device),"vkCreateDevice"); load_device(device); vkGetDeviceQueue(device,physical.queue_family,0,&queue);
        if(mesh.meshShader) { vkCmdDrawMeshTasksEXT=reinterpret_cast<PFN_vkCmdDrawMeshTasksEXT>(vkGetDeviceProcAddr(device,"vkCmdDrawMeshTasksEXT")); if(!vkCmdDrawMeshTasksEXT) throw std::runtime_error("Enabled mesh extension has no dispatch function"); }
        if(acceleration.accelerationStructure) {
#define LOAD_RAY(name) name=reinterpret_cast<PFN_##name>(vkGetDeviceProcAddr(device,#name)); if(!name) throw std::runtime_error("Missing enabled ray function: " #name);
            LOAD_RAY(vkGetBufferDeviceAddress) LOAD_RAY(vkCreateAccelerationStructureKHR) LOAD_RAY(vkDestroyAccelerationStructureKHR)
            LOAD_RAY(vkGetAccelerationStructureBuildSizesKHR) LOAD_RAY(vkCmdBuildAccelerationStructuresKHR) LOAD_RAY(vkGetAccelerationStructureDeviceAddressKHR)
            if(ray_pipeline.rayTracingPipeline) { LOAD_RAY(vkCreateRayTracingPipelinesKHR) LOAD_RAY(vkGetRayTracingShaderGroupHandlesKHR) LOAD_RAY(vkCmdTraceRaysKHR) }
#undef LOAD_RAY
        }
        VkCommandPoolCreateInfo pool{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO}; pool.queueFamilyIndex=physical.queue_family; pool.flags=VK_COMMAND_POOL_CREATE_TRANSIENT_BIT;
        check(vkCreateCommandPool(device,&pool,nullptr,&command_pool),"Create command pool");
        VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO}; ai.commandPool=command_pool; ai.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY; ai.commandBufferCount=1;
        check(vkAllocateCommandBuffers(device,&ai,&command),"Allocate command buffer");
        VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO}; check(vkCreateFence(device,&fi,nullptr,&fence),"Create fence");
    }
    void begin() {
        check(vkResetCommandPool(device,command_pool,0),"Reset command pool");
        VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; bi.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        check(vkBeginCommandBuffer(command,&bi),"Begin command buffer");
    }
    void submit() {
        check(vkEndCommandBuffer(command),"End command buffer"); check(vkResetFences(device,1,&fence),"Reset fence");
        VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO}; si.commandBufferCount=1; si.pCommandBuffers=&command;
        auto submitted=vkQueueSubmit(queue,1,&si,fence);
        if(submitted!=VK_SUCCESS) { abandoned=true; check(submitted,"vkQueueSubmit"); }
        auto waited=vkWaitForFences(device,1,&fence,VK_TRUE,15'000'000'000ull);
        if(waited!=VK_SUCCESS) { abandoned=true; check(waited,"GPU fence wait (15s)"); }
        if(!validation_errors.empty()) throw std::runtime_error("Vulkan validation: "+validation_errors.front());
    }
    Buffer& buffer(VkDeviceSize size,VkBufferUsageFlags usage,VkMemoryPropertyFlags required,VkMemoryPropertyFlags preferred=0) {
        if(!size) throw std::runtime_error("Empty buffers unsupported");
        allocations.emplace_back(); auto& b=allocations.back(); b.size=size;
        VkBufferCreateInfo ci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO}; ci.size=size; ci.usage=usage; ci.sharingMode=VK_SHARING_MODE_EXCLUSIVE;
        check(vkCreateBuffer(device,&ci,nullptr,&b.handle),"Create buffer");
        VkMemoryRequirements requirements{}; vkGetBufferMemoryRequirements(device,b.handle,&requirements); b.allocation_size=requirements.size;
        uint32_t type=UINT32_MAX; int best=-1;
        for(uint32_t i=0;i<physical.memory.memoryTypeCount;++i) {
            auto flags=physical.memory.memoryTypes[i].propertyFlags;
            if((requirements.memoryTypeBits&(1u<<i))&&(flags&required)==required) {
                int score=(flags&preferred)==preferred?1:0;
                if(score>best) { best=score; type=i; }
            }
        }
        if(type==UINT32_MAX) throw std::runtime_error("No compatible Vulkan memory type");
        b.flags=physical.memory.memoryTypes[type].propertyFlags;
        VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO}; ai.allocationSize=requirements.size; ai.memoryTypeIndex=type;
        VkMemoryAllocateFlagsInfo flags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO}; flags.flags=VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
        if(usage&VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT) ai.pNext=&flags;
        check(vkAllocateMemory(device,&ai,nullptr,&b.memory),"Allocate buffer memory"); check(vkBindBufferMemory(device,b.handle,b.memory,0),"Bind buffer memory"); return b;
    }
    void write(Buffer& b,const void* bytes,size_t size) {
        void* mapped=nullptr; check(vkMapMemory(device,b.memory,0,VK_WHOLE_SIZE,0,&mapped),"Map upload"); std::memcpy(mapped,bytes,size);
        if(!(b.flags&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)) { VkMappedMemoryRange range{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE}; range.memory=b.memory; range.size=VK_WHOLE_SIZE; check(vkFlushMappedMemoryRanges(device,1,&range),"Flush upload"); }
        vkUnmapMemory(device,b.memory);
    }
    void barrier(VkBuffer buffer,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkAccessFlags src_access,VkAccessFlags dst_access) {
        VkBufferMemoryBarrier b{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER}; b.srcAccessMask=src_access; b.dstAccessMask=dst_access;
        b.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED; b.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED; b.buffer=buffer; b.size=VK_WHOLE_SIZE;
        vkCmdPipelineBarrier(command,src,dst,0,0,nullptr,1,&b,0,nullptr);
    }
};

static uint64_t shared_memory_bytes(const std::vector<uint32_t>& words,SpvStorageClass storage=SpvStorageClassWorkgroup,uint32_t output_granularity=1,uint64_t* output_components=nullptr) {
    struct Type { SpvOp op; std::vector<uint32_t> args; };
    struct Layout { uint64_t size,alignment; };
    std::unordered_map<uint32_t,Type> types; std::unordered_map<uint32_t,uint64_t> constants;
    std::vector<uint32_t> variables;
    for(size_t at=5;at<words.size();) {
        uint32_t n=words[at]>>16; auto op=static_cast<SpvOp>(words[at]&0xffff);
        if(!n||at+n>words.size()) throw std::runtime_error("Malformed SPIR-V instruction");
        switch(op) {
        case SpvOpTypeBool: case SpvOpTypeInt: case SpvOpTypeFloat: case SpvOpTypeVector: case SpvOpTypeMatrix:
        case SpvOpTypeArray: case SpvOpTypeStruct: case SpvOpTypePointer:
            if(n<2) throw std::runtime_error("Malformed SPIR-V type");
            types.emplace(words[at+1],Type{op,{words.begin()+at+2,words.begin()+at+n}}); break;
        case SpvOpConstant:
            if(n>=4) constants[words[at+2]]=uint64_t(words[at+3])|(n>=5?uint64_t(words[at+4])<<32:0); break;
        case SpvOpVariable:
            if(n>=4&&words[at+3]==uint32_t(storage)) variables.push_back(words[at+1]); break;
        default: break;
        }
        at+=n;
    }
    auto aligned=[](uint64_t n,uint64_t a) { return ((n+a-1)/a)*a; };
    std::function<Layout(uint32_t,int)> layout=[&](uint32_t id,int depth)->Layout {
        if(depth>32||!types.contains(id)) throw std::runtime_error("Unsupported workgroup memory type");
        const auto& t=types.at(id); const auto& a=t.args;
        auto sub=[&](uint32_t child) { return layout(child,depth+1); };
        switch(t.op) {
        case SpvOpTypeBool:return storage==SpvStorageClassOutput?Layout{16,16}:Layout{4,4};
        case SpvOpTypeInt: case SpvOpTypeFloat:
            if(a.empty()||!a[0]||a[0]>64) break; if(storage==SpvStorageClassOutput) return {16,16}; return {a[0]/8,a[0]/8};
        case SpvOpTypePointer: if(a.size()==2) return sub(a[1]); break;
        case SpvOpTypeVector:
            if(storage==SpvStorageClassOutput&&a.size()==2&&a[1]>=2&&a[1]<=4) {
                const auto& scalar=types.at(a[0]); if(scalar.args.empty()||!scalar.args[0]||scalar.args[0]>64) throw std::runtime_error("Unsupported mesh vector width");
                return {aligned(uint64_t(scalar.args[0]/8)*a[1],16),16};
            }
            if(a.size()==2&&a[1]>=2&&a[1]<=4) { auto v=sub(a[0]); return {v.size*a[1],v.alignment*(a[1]==3?4:a[1])}; } break;
        case SpvOpTypeMatrix: case SpvOpTypeArray:
            if(a.size()==2) {
                auto v=sub(a[0]); uint64_t count=t.op==SpvOpTypeArray?(constants.contains(a[1])?constants.at(a[1]):0):a[1];
                if(!count||count>16*1024*1024) break; return {aligned(v.size,v.alignment)*count,v.alignment};
            } break;
        case SpvOpTypeStruct: {
            Layout result{0,1}; for(uint32_t member:a) { auto v=sub(member); result.alignment=std::max(result.alignment,v.alignment); result.size=aligned(result.size,v.alignment)+v.size; }
            result.size=aligned(result.size,result.alignment); return result;
        }
        default:break;
        }
        throw std::runtime_error("Unsupported workgroup memory layout");
    };
    uint64_t total=0; for(uint32_t id:variables) {
        auto v=layout(id,0);
        if(storage==SpvStorageClassOutput) {
            const auto& pointer=types.at(id); if(pointer.op!=SpvOpTypePointer||pointer.args.size()!=2) throw std::runtime_error("Unsupported mesh output pointer layout");
            const auto& array=types.at(pointer.args[1]);
            if(array.op!=SpvOpTypeArray||array.args.size()!=2||!constants.contains(array.args[1])) throw std::runtime_error("Mesh outputs require static outer arrays for allocation checks");
            auto element=layout(array.args[0],0); if(output_components) *output_components+=element.size/4;
            v.size=aligned(element.size,element.alignment)*aligned(constants.at(array.args[1]),std::max(1u,output_granularity));
        }
        total=aligned(total,v.alignment)+v.size; if(total>64*1024*1024) throw std::runtime_error("Excessive shared/output allocation");
    }
    return total;
}

#include "vulkan_reflection.hpp"
#include "vulkan_mesh.hpp"
struct Reflection {
    std::vector<uint32_t> words; SpvReflectShaderModule module{};
    std::array<uint32_t,3> threads{}; uint64_t shared_bytes=0,payload_bytes=0; std::string stage;
    uint32_t output_vertices=0,output_primitives=0; json payload_signature=json::array(); uint64_t output_bytes=0;
    explicit Reflection(const json& p) {
        auto bytes=read(path(p.at("spirv")));
        if(bytes.size()<20||bytes.size()%4||bytes.size()>16*1024*1024) throw std::runtime_error("Invalid SPIR-V byte length");
        words.resize(bytes.size()/4); std::memcpy(words.data(),bytes.data(),bytes.size());
        if(words[0]!=SpvMagicNumber) throw std::runtime_error("Invalid SPIR-V magic");
        auto r=spvReflectCreateShaderModule(bytes.size(),words.data(),&module);
        if(r!=SPV_REFLECT_RESULT_SUCCESS) throw std::runtime_error("SPIR-V reflection failed: "+std::to_string(r));
        stage=p.value("stage","compute");
        auto expected=stage=="vertex"?SPV_REFLECT_SHADER_STAGE_VERTEX_BIT:stage=="pixel"?SPV_REFLECT_SHADER_STAGE_FRAGMENT_BIT:stage=="geometry"?SPV_REFLECT_SHADER_STAGE_GEOMETRY_BIT:stage=="hull"?SPV_REFLECT_SHADER_STAGE_TESSELLATION_CONTROL_BIT:stage=="domain"?SPV_REFLECT_SHADER_STAGE_TESSELLATION_EVALUATION_BIT:stage=="mesh"?SPV_REFLECT_SHADER_STAGE_MESH_BIT_EXT:stage=="amplification"?SPV_REFLECT_SHADER_STAGE_TASK_BIT_EXT:SPV_REFLECT_SHADER_STAGE_COMPUTE_BIT;
        const std::map<std::string,SpvReflectShaderStageFlagBits> ray_stages={{"raygeneration",SPV_REFLECT_SHADER_STAGE_RAYGEN_BIT_KHR},{"miss",SPV_REFLECT_SHADER_STAGE_MISS_BIT_KHR},{"closesthit",SPV_REFLECT_SHADER_STAGE_CLOSEST_HIT_BIT_KHR},{"anyhit",SPV_REFLECT_SHADER_STAGE_ANY_HIT_BIT_KHR},{"intersection",SPV_REFLECT_SHADER_STAGE_INTERSECTION_BIT_KHR},{"callable",SPV_REFLECT_SHADER_STAGE_CALLABLE_BIT_KHR}};
        if(ray_stages.contains(stage)) expected=ray_stages.at(stage);
        if(module.entry_point_count!=1||module.shader_stage!=expected||p.at("entry").get<std::string>()!=module.entry_point_name) throw std::runtime_error("Expected the declared single shader entry point/stage");
        if(module.push_constant_block_count||module.spec_constant_count) throw std::runtime_error("Push/specialization constants are not supported by project v1");
        if(stage=="compute"||stage=="mesh"||stage=="amplification") { auto size=module.entry_points[0].local_size; threads={size.x,size.y,size.z};
            for(auto t:threads) if(!t||t==SPV_REFLECT_EXECUTION_MODE_SPEC_CONSTANT) throw std::runtime_error("Static nonzero numthreads required"); }
        shared_bytes=shared_memory_bytes(words);
        if(stage=="mesh"||stage=="amplification") {
            payload_bytes=shared_memory_bytes(words,SpvStorageClassTaskPayloadWorkgroupEXT);
            payload_signature=mesh_payload_signature(words); if(stage=="mesh") output_bytes=shared_memory_bytes(words,SpvStorageClassOutput);
            for(size_t at=5;at<words.size();) { uint32_t n=words[at]>>16;
                if((words[at]&0xffff)==SpvOpExecutionMode&&n>=4) { if(words[at+2]==SpvExecutionModeOutputVertices) output_vertices=words[at+3]; if(words[at+2]==SpvExecutionModeOutputPrimitivesEXT) output_primitives=words[at+3]; }
                at+=n;
            }
        }
        check_spv_bindings(module,p);
        if(stage=="pixel") for(uint32_t i=0;i<module.output_variable_count;++i) {
            auto& output=*module.output_variables[i];
            if(output.built_in==SpvBuiltInFragStencilRefEXT) throw std::runtime_error("Shader stencil reference export is not enabled; use fixed stencil_reference state");
            if(output.built_in==SpvBuiltInFragDepth&&!p.at("pipeline").contains("depth_stencil")) throw std::runtime_error("Depth/stencil outputs require a depth/stencil replay context");
            if(output.decoration_flags&SPV_REFLECT_DECORATION_BUILT_IN) continue;
            auto targets=layout::targets(p.at("pipeline")); if(output.location>=targets.size()) throw std::runtime_error("Multiple render targets require declared attachments for every pixel output");
            SpvReflectDescriptorBinding binding{}; binding.type_description=output.type_description; check_spv_image_type(binding,targets.at(output.location).at("format"));
        }
    }
    ~Reflection() { spvReflectDestroyShaderModule(&module); }
    json info() const {
        json bindings=json::array(),caps=json::array();
        for(uint32_t i=0;i<module.descriptor_binding_count;++i) { auto& b=module.descriptor_bindings[i]; bindings.push_back({{"binding",b.binding},{"set",b.set},{"descriptor_type",b.descriptor_type},{"name",b.name?b.name:""}}); }
        for(uint32_t i=0;i<module.capability_count;++i) caps.push_back(uint32_t(module.capabilities[i].value));
        return {{"threads",threads},{"shared_memory_bytes",shared_bytes},{"payload_bytes_estimate",payload_bytes},{"output_vertices",output_vertices},{"output_primitives",output_primitives},{"bindings",bindings},{"capabilities",caps}};
    }
    void check_device(const Physical& p) const {
        const auto& limits=p.properties.limits;
        uint64_t invocations=1;
        auto& m=p.mesh_props; bool mesh=stage=="mesh",task=stage=="amplification";
        for(size_t i=0;i<3;++i) { auto maximum=mesh?m.maxMeshWorkGroupSize[i]:task?m.maxTaskWorkGroupSize[i]:limits.maxComputeWorkGroupSize[i]; if(threads[i]>maximum) throw std::runtime_error("numthreads exceeds Vulkan device group dimensions"); invocations*=threads[i]; }
        auto max_invocations=mesh?m.maxMeshWorkGroupInvocations:task?m.maxTaskWorkGroupInvocations:limits.maxComputeWorkGroupInvocations; auto max_shared=mesh?m.maxMeshSharedMemorySize:task?m.maxTaskSharedMemorySize:limits.maxComputeSharedMemorySize;
        if(invocations>max_invocations||shared_bytes>max_shared) throw std::runtime_error("Workgroup threads/shared memory exceed Vulkan device limits");
        if((mesh||task)&&(payload_bytes>m.maxTaskPayloadSize||shared_bytes+payload_bytes>(mesh?m.maxMeshPayloadAndSharedMemorySize:m.maxTaskPayloadAndSharedMemorySize))) throw std::runtime_error("Task payload/shared memory exceeds device limits");
        if(mesh&&(output_vertices>m.maxMeshOutputVertices||output_primitives>m.maxMeshOutputPrimitives)) throw std::runtime_error("Mesh output count exceeds device limits");
        // Use the larger allocation granularity for both kinds of output. Index
        // arrays and natural-layout padding are also counted: deliberately conservative.
        uint64_t output_components=0;
        auto allocated_output=mesh?shared_memory_bytes(words,SpvStorageClassOutput,std::max(m.meshOutputPerVertexGranularity,m.meshOutputPerPrimitiveGranularity),&output_components):0;
        if(mesh&&(allocated_output>m.maxMeshOutputMemorySize||allocated_output+payload_bytes>m.maxMeshPayloadAndOutputMemorySize||output_components>m.maxMeshOutputComponents)) throw std::runtime_error("Conservative mesh output/payload allocation exceeds device limits: bytes="+std::to_string(allocated_output)+", components="+std::to_string(output_components));
        for(uint32_t i=0;i<module.capability_count;++i) {
            auto cap=module.capabilities[i].value; bool enabled=false; VkSubgroupFeatureFlags subgroup=0;
            switch(cap) {
            case SpvCapabilityMatrix:case SpvCapabilityShader:enabled=true;break;
            case SpvCapabilityVulkanMemoryModel:enabled=bool(p.memory_model.vulkanMemoryModel);break;
            case SpvCapabilityVulkanMemoryModelDeviceScope:enabled=bool(p.memory_model.vulkanMemoryModelDeviceScope);break;
            case SpvCapabilityRayTracingKHR:enabled=p.info.at("ray_tracing").at("ray_pipeline").get<bool>();break;
            case SpvCapabilityRayQueryKHR:enabled=p.info.at("ray_tracing").at("ray_query").get<bool>();break;
            case SpvCapabilityUniformBufferArrayDynamicIndexing:enabled=bool(p.features.shaderUniformBufferArrayDynamicIndexing);break;
            case SpvCapabilityStorageBufferArrayDynamicIndexing:enabled=bool(p.features.shaderStorageBufferArrayDynamicIndexing);break;
            case SpvCapabilitySampledImageArrayDynamicIndexing:enabled=bool(p.features.shaderSampledImageArrayDynamicIndexing);break;
            case SpvCapabilityStorageImageArrayDynamicIndexing:enabled=bool(p.features.shaderStorageImageArrayDynamicIndexing);break;
            case SpvCapabilityGeometry:enabled=bool(p.features.geometryShader);break;
            case SpvCapabilityMeshShadingEXT:enabled=bool(p.mesh.meshShader)&&(!task||bool(p.mesh.taskShader));break;
            case SpvCapabilityTessellation:enabled=bool(p.features.tessellationShader);break;
            case SpvCapabilityGeometryPointSize:case SpvCapabilityTessellationPointSize:enabled=bool(p.features.shaderTessellationAndGeometryPointSize);break;
            case SpvCapabilityClipDistance:enabled=bool(p.features.shaderClipDistance);break;
            case SpvCapabilityCullDistance:enabled=bool(p.features.shaderCullDistance);break;
            case SpvCapabilitySampled1D:case SpvCapabilityImage1D:case SpvCapabilitySampledBuffer:case SpvCapabilityImageBuffer:case SpvCapabilityImageQuery:enabled=true;break;
            case SpvCapabilityImageCubeArray:case SpvCapabilitySampledCubeArray:enabled=bool(p.features.imageCubeArray);break;
            case SpvCapabilityStorageImageReadWithoutFormat:enabled=bool(p.features.shaderStorageImageReadWithoutFormat);break;
            case SpvCapabilityStorageImageWriteWithoutFormat:enabled=bool(p.features.shaderStorageImageWriteWithoutFormat);break;
            case SpvCapabilityStorageImageExtendedFormats:enabled=bool(p.features.shaderStorageImageExtendedFormats);break;
            case SpvCapabilityFloat64:enabled=bool(p.features.shaderFloat64);break;
            case SpvCapabilityInt64:enabled=bool(p.features.shaderInt64);break;
            case SpvCapabilityInt16:enabled=bool(p.features.shaderInt16);break;
            case SpvCapabilityFloat16:enabled=bool(p.arithmetic16.shaderFloat16);break;
            case SpvCapabilityInt8:enabled=bool(p.arithmetic16.shaderInt8);break;
            case SpvCapabilityStorageBuffer16BitAccess:enabled=bool(p.storage16.storageBuffer16BitAccess);break;
            case SpvCapabilityUniformAndStorageBuffer16BitAccess:enabled=bool(p.storage16.uniformAndStorageBuffer16BitAccess);break;
            case SpvCapabilityStorageBuffer8BitAccess:enabled=bool(p.storage8.storageBuffer8BitAccess);break;
            case SpvCapabilityUniformAndStorageBuffer8BitAccess:enabled=bool(p.storage8.uniformAndStorageBuffer8BitAccess);break;
            // Float-controls are core in Vulkan 1.2; individual execution modes
            // still have to be supported for their declared bit width below.
            case SpvCapabilitySignedZeroInfNanPreserve:case SpvCapabilityDenormPreserve:
            case SpvCapabilityDenormFlushToZero:case SpvCapabilityRoundingModeRTE:
            case SpvCapabilityRoundingModeRTZ:enabled=true;break;
            case SpvCapabilityGroupNonUniform:subgroup=VK_SUBGROUP_FEATURE_BASIC_BIT;break;
            case SpvCapabilityGroupNonUniformVote:subgroup=VK_SUBGROUP_FEATURE_VOTE_BIT;break;
            case SpvCapabilityGroupNonUniformArithmetic:subgroup=VK_SUBGROUP_FEATURE_ARITHMETIC_BIT;break;
            case SpvCapabilityGroupNonUniformBallot:subgroup=VK_SUBGROUP_FEATURE_BALLOT_BIT;break;
            case SpvCapabilityGroupNonUniformShuffle:subgroup=VK_SUBGROUP_FEATURE_SHUFFLE_BIT;break;
            case SpvCapabilityGroupNonUniformShuffleRelative:subgroup=VK_SUBGROUP_FEATURE_SHUFFLE_RELATIVE_BIT;break;
            case SpvCapabilityGroupNonUniformClustered:subgroup=VK_SUBGROUP_FEATURE_CLUSTERED_BIT;break;
            case SpvCapabilityGroupNonUniformQuad:subgroup=VK_SUBGROUP_FEATURE_QUAD_BIT;break;
            default:break;
            }
            if(subgroup) enabled=(p.subgroup.supportedStages&uint32_t(module.shader_stage))&&(p.subgroup.supportedOperations&subgroup);
            if(!enabled) throw std::runtime_error("SPIR-V capability unsupported or not enabled: "+std::to_string(cap));
        }
        for(size_t at=5;at<words.size();) {
            uint32_t n=words[at]>>16;
            if((words[at]&0xffff)==SpvOpExecutionMode && n>=4) {
                auto mode=static_cast<SpvExecutionMode>(words[at+2]); uint32_t width=words[at+3];
                const auto& f=p.floats; bool relevant=true,supported=false;
                auto choose=[&](VkBool32 a,VkBool32 b,VkBool32 c) { return width==16?a:width==32?b:width==64?c:VK_FALSE; };
                switch(mode) {
                case SpvExecutionModeSignedZeroInfNanPreserve:supported=choose(f.shaderSignedZeroInfNanPreserveFloat16,f.shaderSignedZeroInfNanPreserveFloat32,f.shaderSignedZeroInfNanPreserveFloat64);break;
                case SpvExecutionModeDenormPreserve:supported=choose(f.shaderDenormPreserveFloat16,f.shaderDenormPreserveFloat32,f.shaderDenormPreserveFloat64);break;
                case SpvExecutionModeDenormFlushToZero:supported=choose(f.shaderDenormFlushToZeroFloat16,f.shaderDenormFlushToZeroFloat32,f.shaderDenormFlushToZeroFloat64);break;
                case SpvExecutionModeRoundingModeRTE:supported=choose(f.shaderRoundingModeRTEFloat16,f.shaderRoundingModeRTEFloat32,f.shaderRoundingModeRTEFloat64);break;
                case SpvExecutionModeRoundingModeRTZ:supported=choose(f.shaderRoundingModeRTZFloat16,f.shaderRoundingModeRTZFloat32,f.shaderRoundingModeRTZFloat64);break;
                default:relevant=false;break;
                }
                if(relevant&&!supported) throw std::runtime_error("Unsupported float-control execution mode "+std::to_string(mode)+" for width "+std::to_string(width));
            }
            at+=n;
        }
    }
};

#include "vulkan_resources.hpp"
#include "vulkan_graphics.hpp"
#include "vulkan_compute.hpp"
#include "vulkan_ray_pipeline.hpp"
static json run(const json& p) {
    if(p.contains("pipeline")&&p.at("pipeline").value("type","")=="graphics") return run_graphics(p);
    if(p.contains("pipeline")&&p.at("pipeline").value("type","")=="raytracing") return run_ray_pipeline(p);
    return run_compute(p);
}
int main(int argc,char** argv) {
    try {
        if(argc==2&&std::string(argv[1])=="--probe") {
            Session session; json items=json::array(); for(auto& p:session.devices()) items.push_back(p.info);
            std::cout<<json({{"ok",true},{"adapters",items},{"available_layers",session.available_layers}}).dump()<<std::endl;
        } else {
            json request;
            if(argc==3&&std::string(argv[1])=="--request") {
                std::ifstream input(argv[2]); if(!input) throw std::runtime_error("Cannot open request file"); input>>request;
            } else if(argc==1) std::cin>>request;
            else throw std::runtime_error("Use --probe, --request FILE, or stdin");
            std::cout<<run(request.at("parameters")).dump()<<std::endl;
        }
    } catch(const VkFailure& e) {
        std::cout<<json({{"ok",false},{"error",e.what()},{"code",e.result==VK_TIMEOUT?"Timeout":e.result==VK_ERROR_DEVICE_LOST?"DeviceLost":"BackendError"}}).dump()<<std::endl;
    } catch(const std::exception& e) { std::cout<<json({{"ok",false},{"error",e.what()},{"code","BackendError"}}).dump()<<std::endl; }
    return 0;
}
