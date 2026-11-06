#pragma once
#include "Runtime/Launch/Resources/Version.h"
#include "RHI.h"
#include "ShaderCompilerJobTypes.h"

namespace CyShaderForge
{
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 8
    using FCompiledShaderHash=FShaderHash;
#else
    using FCompiledShaderHash=FSHAHash;
#endif
    inline FShaderCompileJobKey ShaderJobKey(const FShaderType* Type,const FVertexFactoryType* Factory,int32 Permutation,EShaderPlatform Platform)
    {
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 8
        return FShaderCompileJobKey(Type,Platform,Factory,Permutation);
#else
        return FShaderCompileJobKey(Type,Factory,Permutation);
#endif
    }
    // UE 5.7 changed the material-resource selector from feature level to shader platform.
    template<typename T> auto* ActiveMaterialResource(T* Material)
    {
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 7
        return Material->GetMaterialResource(GMaxRHIShaderPlatform);
#else
        return Material->GetMaterialResource(GMaxRHIFeatureLevel);
#endif
    }
}
