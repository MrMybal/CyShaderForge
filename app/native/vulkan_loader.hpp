#pragma once
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include <stdexcept>
#include <string>
#ifdef _WIN32
#include <windows.h>
#else
#include <dlfcn.h>
#endif

// Only compute/core functions are loaded. No surface, swapchain or SDK runtime.
#define CYSF_VK_GLOBAL(F) F(vkCreateInstance) F(vkEnumerateInstanceVersion) F(vkEnumerateInstanceLayerProperties) F(vkEnumerateInstanceExtensionProperties)
#define CYSF_VK_INSTANCE(F) F(vkDestroyInstance) F(vkEnumeratePhysicalDevices) F(vkEnumerateDeviceExtensionProperties) F(vkGetPhysicalDeviceProperties2) F(vkGetPhysicalDeviceFeatures) F(vkGetPhysicalDeviceFeatures2) F(vkGetPhysicalDeviceMemoryProperties) F(vkGetPhysicalDeviceQueueFamilyProperties) F(vkGetPhysicalDeviceFormatProperties) F(vkGetPhysicalDeviceImageFormatProperties) F(vkCreateDevice) F(vkGetDeviceProcAddr)
#define CYSF_VK_DEVICE(F) F(vkDestroyDevice) F(vkGetDeviceQueue) F(vkCreateBuffer) F(vkDestroyBuffer) F(vkGetBufferMemoryRequirements) F(vkAllocateMemory) F(vkFreeMemory) F(vkBindBufferMemory) F(vkMapMemory) F(vkUnmapMemory) F(vkFlushMappedMemoryRanges) F(vkInvalidateMappedMemoryRanges) F(vkCreateCommandPool) F(vkDestroyCommandPool) F(vkAllocateCommandBuffers) F(vkResetCommandPool) F(vkBeginCommandBuffer) F(vkEndCommandBuffer) F(vkCreateFence) F(vkDestroyFence) F(vkResetFences) F(vkWaitForFences) F(vkQueueSubmit) F(vkCmdCopyBuffer) F(vkCmdPipelineBarrier) F(vkCreateShaderModule) F(vkDestroyShaderModule) F(vkCreateDescriptorSetLayout) F(vkDestroyDescriptorSetLayout) F(vkCreateDescriptorPool) F(vkDestroyDescriptorPool) F(vkAllocateDescriptorSets) F(vkUpdateDescriptorSets) F(vkCreatePipelineLayout) F(vkDestroyPipelineLayout) F(vkCreateComputePipelines) F(vkDestroyPipeline) F(vkCmdBindPipeline) F(vkCmdBindDescriptorSets) F(vkCmdDispatch) F(vkCreateQueryPool) F(vkDestroyQueryPool) F(vkCmdResetQueryPool) F(vkCmdWriteTimestamp) F(vkGetQueryPoolResults)
#define CYSF_VK_DECLARE(name) inline PFN_##name name=nullptr;
#define CYSF_VK_RESOURCES(F) F(vkCreateImage) F(vkDestroyImage) F(vkGetImageMemoryRequirements) F(vkBindImageMemory) F(vkCreateImageView) F(vkDestroyImageView) F(vkCreateSampler) F(vkDestroySampler) F(vkCreateBufferView) F(vkDestroyBufferView) F(vkCmdCopyBufferToImage) F(vkCmdCopyImageToBuffer)
#define CYSF_VK_GRAPHICS(F) F(vkCreateRenderPass) F(vkDestroyRenderPass) F(vkCreateFramebuffer) F(vkDestroyFramebuffer) F(vkCreateGraphicsPipelines) F(vkCmdBeginRenderPass) F(vkCmdEndRenderPass) F(vkCmdDraw) F(vkCmdDrawIndexed) F(vkCmdBindVertexBuffers) F(vkCmdBindIndexBuffer) F(vkCmdClearColorImage) F(vkCmdClearDepthStencilImage) F(vkCmdResolveImage)
inline PFN_vkGetInstanceProcAddr vkGetInstanceProcAddr=nullptr;
inline PFN_vkCmdDrawMeshTasksEXT vkCmdDrawMeshTasksEXT=nullptr;
inline PFN_vkGetBufferDeviceAddress vkGetBufferDeviceAddress=nullptr;
inline PFN_vkCreateAccelerationStructureKHR vkCreateAccelerationStructureKHR=nullptr;
inline PFN_vkDestroyAccelerationStructureKHR vkDestroyAccelerationStructureKHR=nullptr;
inline PFN_vkGetAccelerationStructureBuildSizesKHR vkGetAccelerationStructureBuildSizesKHR=nullptr;
inline PFN_vkCmdBuildAccelerationStructuresKHR vkCmdBuildAccelerationStructuresKHR=nullptr;
inline PFN_vkGetAccelerationStructureDeviceAddressKHR vkGetAccelerationStructureDeviceAddressKHR=nullptr;
inline PFN_vkCreateRayTracingPipelinesKHR vkCreateRayTracingPipelinesKHR=nullptr;
inline PFN_vkGetRayTracingShaderGroupHandlesKHR vkGetRayTracingShaderGroupHandlesKHR=nullptr;
inline PFN_vkCmdTraceRaysKHR vkCmdTraceRaysKHR=nullptr;
CYSF_VK_GLOBAL(CYSF_VK_DECLARE)
CYSF_VK_INSTANCE(CYSF_VK_DECLARE)
CYSF_VK_DEVICE(CYSF_VK_DECLARE)
CYSF_VK_RESOURCES(CYSF_VK_DECLARE)
CYSF_VK_GRAPHICS(CYSF_VK_DECLARE)
#undef CYSF_VK_DECLARE

inline void load_vulkan() {
#ifdef _WIN32
    auto dll=LoadLibraryExW(L"vulkan-1.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(dll) vkGetInstanceProcAddr=reinterpret_cast<PFN_vkGetInstanceProcAddr>(GetProcAddress(dll,"vkGetInstanceProcAddr"));
#elif defined(__ANDROID__)
    auto dll=dlopen("libvulkan.so",RTLD_NOW|RTLD_LOCAL);
    if(dll) vkGetInstanceProcAddr=reinterpret_cast<PFN_vkGetInstanceProcAddr>(dlsym(dll,"vkGetInstanceProcAddr"));
#else
    auto dll=dlopen("libvulkan.so.1",RTLD_NOW|RTLD_LOCAL);
    if(dll) vkGetInstanceProcAddr=reinterpret_cast<PFN_vkGetInstanceProcAddr>(dlsym(dll,"vkGetInstanceProcAddr"));
#endif
    if(!vkGetInstanceProcAddr) throw std::runtime_error("Vulkan loader unavailable; install the GPU vendor's Vulkan driver");
#define CYSF_VK_LOAD_GLOBAL(name) name=reinterpret_cast<PFN_##name>(vkGetInstanceProcAddr(VK_NULL_HANDLE,#name)); if(!name) throw std::runtime_error("Missing Vulkan function: " #name);
    CYSF_VK_GLOBAL(CYSF_VK_LOAD_GLOBAL)
#undef CYSF_VK_LOAD_GLOBAL
}
inline void load_instance(VkInstance instance) {
#define CYSF_VK_LOAD_INSTANCE(name) name=reinterpret_cast<PFN_##name>(vkGetInstanceProcAddr(instance,#name)); if(!name) throw std::runtime_error("Missing Vulkan instance function: " #name);
    CYSF_VK_INSTANCE(CYSF_VK_LOAD_INSTANCE)
#undef CYSF_VK_LOAD_INSTANCE
}
inline void load_device(VkDevice device) {
#define CYSF_VK_LOAD_DEVICE(name) name=reinterpret_cast<PFN_##name>(vkGetDeviceProcAddr(device,#name)); if(!name) throw std::runtime_error("Missing Vulkan device function: " #name);
    CYSF_VK_DEVICE(CYSF_VK_LOAD_DEVICE)
    CYSF_VK_RESOURCES(CYSF_VK_LOAD_DEVICE)
    CYSF_VK_GRAPHICS(CYSF_VK_LOAD_DEVICE)
#undef CYSF_VK_LOAD_DEVICE
}
