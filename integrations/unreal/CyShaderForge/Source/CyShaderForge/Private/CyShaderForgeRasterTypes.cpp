#include "GlobalShader.h"
#include "MaterialShader.h"
#include "MaterialDomain.h"
#include "ShaderParameterStruct.h"

class FCysfRasterVS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfRasterVS);
    SHADER_USE_PARAMETER_STRUCT(FCysfRasterVS, FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters, ) END_SHADER_PARAMETER_STRUCT()
    static bool ShouldCompilePermutation(const FGlobalShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData);
    }
};
class FCysfRasterPS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfRasterPS);
    SHADER_USE_PARAMETER_STRUCT(FCysfRasterPS, FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters, ) END_SHADER_PARAMETER_STRUCT()
    static bool ShouldCompilePermutation(const FGlobalShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData);
    }
};
IMPLEMENT_GLOBAL_SHADER(FCysfRasterVS, "/Plugin/CyShaderForge/Private/Raster.usf", "MainVS", SF_Vertex);
IMPLEMENT_GLOBAL_SHADER(FCysfRasterPS, "/Plugin/CyShaderForge/Private/Raster.usf", "MainPS", SF_Pixel);

class FCysfMaterialPreviewPS : public FMaterialShader
{
    DECLARE_SHADER_TYPE(FCysfMaterialPreviewPS, Material);
public:
    FCysfMaterialPreviewPS() = default;
    FCysfMaterialPreviewPS(const ShaderMetaType::CompiledShaderInitializerType& Initializer) : FMaterialShader(Initializer) {}
    static bool ShouldCompilePermutation(const FMaterialShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData) &&
            Parameters.MaterialParameters.MaterialDomain == MD_Surface &&
            Parameters.MaterialParameters.ShadingModels.HasOnlyShadingModel(MSM_Unlit);
    }
};
IMPLEMENT_MATERIAL_SHADER_TYPE(, FCysfMaterialPreviewPS, TEXT("/Plugin/CyShaderForge/Private/MaterialPreview.usf"), TEXT("MainPS"), SF_Pixel);

class FCysfMaterialTexturePS : public FMaterialShader
{
    DECLARE_SHADER_TYPE(FCysfMaterialTexturePS, Material);
public:
    FCysfMaterialTexturePS()=default;
    FCysfMaterialTexturePS(const ShaderMetaType::CompiledShaderInitializerType& Initializer):FMaterialShader(Initializer) {}
    static bool ShouldCompilePermutation(const FMaterialShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData) &&
            Parameters.MaterialParameters.MaterialDomain==MD_Surface && Parameters.MaterialParameters.ShadingModels.HasOnlyShadingModel(MSM_Unlit) &&
            Parameters.MaterialParameters.NumCustomizedUVs==1;
    }
};
IMPLEMENT_MATERIAL_SHADER_TYPE(,FCysfMaterialTexturePS,TEXT("/Plugin/CyShaderForge/Private/MaterialTexture.usf"),TEXT("MainPS"),SF_Pixel);

class FCysfMaterialMipPS : public FMaterialShader
{
    DECLARE_SHADER_TYPE(FCysfMaterialMipPS, Material);
public:
    FCysfMaterialMipPS()=default;
    FCysfMaterialMipPS(const ShaderMetaType::CompiledShaderInitializerType& Initializer):FMaterialShader(Initializer) {}
    static bool ShouldCompilePermutation(const FMaterialShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData) &&
            Parameters.MaterialParameters.MaterialDomain==MD_Surface && Parameters.MaterialParameters.ShadingModels.HasOnlyShadingModel(MSM_Unlit) &&
            Parameters.MaterialParameters.NumCustomizedUVs==2;
    }
};
IMPLEMENT_MATERIAL_SHADER_TYPE(,FCysfMaterialMipPS,TEXT("/Plugin/CyShaderForge/Private/MaterialMip.usf"),TEXT("MainPS"),SF_Pixel);

class FCysfMaterialTrilinearPS : public FMaterialShader
{
    DECLARE_SHADER_TYPE(FCysfMaterialTrilinearPS, Material);
public:
    FCysfMaterialTrilinearPS()=default;
    FCysfMaterialTrilinearPS(const ShaderMetaType::CompiledShaderInitializerType& Initializer):FMaterialShader(Initializer) {}
    static bool ShouldCompilePermutation(const FMaterialShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData) &&
            Parameters.MaterialParameters.MaterialDomain==MD_Surface && Parameters.MaterialParameters.ShadingModels.HasOnlyShadingModel(MSM_Unlit) &&
            Parameters.MaterialParameters.NumCustomizedUVs==3;
    }
};
IMPLEMENT_MATERIAL_SHADER_TYPE(,FCysfMaterialTrilinearPS,TEXT("/Plugin/CyShaderForge/Private/MaterialTrilinear.usf"),TEXT("MainPS"),SF_Pixel);

class FCysfMaterialArrayPS : public FMaterialShader
{
    DECLARE_SHADER_TYPE(FCysfMaterialArrayPS, Material);
public:
    FCysfMaterialArrayPS()=default;
    FCysfMaterialArrayPS(const ShaderMetaType::CompiledShaderInitializerType& Initializer):FMaterialShader(Initializer) {}
    static bool ShouldCompilePermutation(const FMaterialShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData) &&
            Parameters.MaterialParameters.MaterialDomain==MD_Surface && Parameters.MaterialParameters.ShadingModels.HasOnlyShadingModel(MSM_Unlit) &&
            Parameters.MaterialParameters.NumCustomizedUVs==4;
    }
};
IMPLEMENT_MATERIAL_SHADER_TYPE(,FCysfMaterialArrayPS,TEXT("/Plugin/CyShaderForge/Private/MaterialArray.usf"),TEXT("MainPS"),SF_Pixel);

