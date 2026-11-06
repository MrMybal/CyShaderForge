#include "CyShaderForgeBridge.h"
#include "CyShaderForgeCompat.h"
#include "CyShaderForgeMaterialInputs.h"
#include "CyShaderForgeTextureFixture.h"
#include "CyShaderForgeArrayFixture.h"
#include "Engine/Texture2D.h"
#include "AssetCompilingManager.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "Materials/Material.h"
#include "MaterialShaderPrecompileMode.h"
#include "MaterialShared.h"
#include "MaterialDomain.h"
#include "Materials/MaterialExpressionConstant3Vector.h"
#include "Materials/MaterialExpressionVectorParameter.h"
#include "Materials/MaterialExpressionScalarParameter.h"
#include "Materials/MaterialExpressionMultiply.h"
#include "Materials/MaterialExpressionAdd.h"
#include "Materials/MaterialExpressionTextureSampleParameter2D.h"
#include "Materials/MaterialExpressionTextureSampleParameter2DArray.h"
#include "Materials/MaterialExpressionTextureCoordinate.h"
#include "Materials/MaterialExpressionAppendVector.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Misc/PackageName.h"
#include "RenderingThread.h"
#include "ShaderCompiler.h"
#include "RHIShaderPlatform.h"
#include "UObject/Package.h"
#include "UObject/SavePackage.h"

namespace CyShaderForge
{
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    FString HashFile(const FString&);
    bool MaterialDemo(const FString& Destination, FString& Error)
    {
        if (!MaterialSmoke(Destination,Error,false)) return false;
        auto Index=ReadJson(Destination/TEXT("material-capture.json"));
        TArray<FString> Selected;
        for (const auto& Value : Index->GetArrayField(TEXT("debug_dumps")))
        {
            const auto Row=Value->AsObject();
            if (Row->GetStringField(TEXT("origin")).Contains(TEXT("FCysfMaterialPreviewPS"))) Selected.Add(Row->GetStringField(TEXT("file")));
        }
        if (Selected.Num()!=1 || !Index->HasTypedField<EJson::Object>(TEXT("material_context")))
        { Error=TEXT("Controlled material demo requires exactly one fixture pixel shader and asset context"); return false; }
        const FString Root=Destination/TEXT("preview"), Capture=Root/TEXT("capture");
        if (!ImportDebugDump(Destination/Selected[0],LegacyShaderPlatformToShaderFormat(GMaxRHIShaderPlatform).ToString(),TEXT("pixel"),TEXT("MainPS"),TEXT("material"),TEXT("FCysfMaterialPreviewPS"),FString(),0,Capture,Error)) return false;
        auto Manifest=ReadJson(Capture/TEXT("capture.json")); auto State=MakeShared<FJsonObject>(); State->Values=Index->GetObjectField(TEXT("material_context"))->Values;
        const FString Relative=TEXT("material-assets/M_Controlled.uasset");
        IFileManager::Get().MakeDirectory(*(Capture/TEXT("material-assets")),true);
        if (IFileManager::Get().Copy(*(Capture/Relative),*(Destination/TEXT("M_Controlled.uasset")))!=COPY_OK)
        { Error=TEXT("Could not snapshot material demo asset"); return false; }
        State->SetStringField(TEXT("asset_file"),Relative); Manifest->SetObjectField(TEXT("material_context"),State);
        Manifest->GetObjectField(TEXT("files"))->SetStringField(Relative,HashFile(Capture/Relative));
        if (!WriteJson(Capture/TEXT("capture.json"),Manifest.ToSharedRef()) || !CompileCapture(Capture,Capture/TEXT("source.hlsl"),Root/TEXT("compiled"),Error) ||
            !ValidateRaster(Capture,Capture/TEXT("source.hlsl"),Root/TEXT("compiled/shader.uebin"),Root/TEXT("compiled/compilation.json"),Root/TEXT("validation"),Error)) return false;
        const auto Receipt=ReadJson(Root/TEXT("validation/validation.json")); const bool bPassed=Receipt->GetBoolField(TEXT("outputs_validated"));
        Index->SetBoolField(TEXT("outputs_validated"),bPassed); Index->SetStringField(TEXT("workload_id"),TEXT("controlled_material_v1"));
        Index->SetArrayField(TEXT("cases"),Receipt->GetArrayField(TEXT("cases")));
        int32 Pixels=0;
        for (const auto& Value : Receipt->GetArrayField(TEXT("cases"))) { const auto Case=Value->AsObject(); Pixels+=Case->GetIntegerField(TEXT("width"))*Case->GetIntegerField(TEXT("height")); }
        Index->SetNumberField(TEXT("pixels"),Pixels);
        Index->SetStringField(TEXT("validation_receipt"),TEXT("preview/validation/validation.json"));
        Index->SetStringField(TEXT("validation_sha256"),HashFile(Root/TEXT("validation/validation.json")));
        Index->SetStringField(TEXT("scope"),TEXT("Original controlled Material artifact replay; no general Canvas, scene, cook or performance claim"));
        if (!WriteJson(Destination/TEXT("material-capture.json"),Index.ToSharedRef())) return false;
        if (!bPassed) Error=TEXT("Original controlled material failed raster validation");
        return bPassed;
    }
    bool MaterialSmoke(const FString& Destination, FString& Error, bool bRenderPreview, bool bParameterized, bool bTextured, bool bMipped, bool bTrilinear, bool bArray)
    {
        if (bRenderPreview) return MaterialDemo(Destination,Error);
        if (!GDynamicRHI || GUsingNullRHI) { Error = TEXT("Material validation requires a real RHI"); return false; }
        if (IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Choose a new material proof directory"); return false; }
        IFileManager::Get().MakeDirectory(*Destination, true);
        auto* Dump = IConsoleManager::Get().FindConsoleVariable(TEXT("r.DumpShaderDebugInfo"));
        if (Dump) Dump->Set(1, ECVF_SetByCode);
        const FDateTime Started = FDateTime::UtcNow();
        TArray<TSharedPtr<FJsonValue>> Dependencies; UTexture* DefaultTexture=nullptr;
        if (bArray) { if (!PrepareArrayAssets(Destination,Dependencies,DefaultTexture,Error)) return false; }
        else if (bTextured) { UTexture2D* Texture=nullptr; if (!PrepareTextureAssets(Destination,Dependencies,Texture,Error,bMipped,bTrilinear)) return false; DefaultTexture=Texture; }
        const FString ObjectName=bArray ? TEXT("M_ArrayTextured") : bTrilinear ? TEXT("M_Trilinear") : bMipped ? TEXT("M_MipTextured") : bTextured ? TEXT("M_Textured") : bParameterized ? TEXT("M_Parameterized") : TEXT("M_Controlled");
        const FString AssetName = TEXT("/Game/CysfDemo/")+ObjectName;
        UMaterial* Material = LoadObject<UMaterial>(nullptr, *AssetName);
        if (!Material)
        {
            UPackage* Package = CreatePackage(*AssetName);
            Material = NewObject<UMaterial>(Package, *ObjectName, RF_Public | RF_Standalone);
            Material->MaterialDomain = MD_Surface; Material->SetShadingModel(MSM_Unlit);
            if (bTextured)
            {
                Material->NumCustomizedUVs=bArray ? 4 : bTrilinear ? 3 : bMipped ? 2 : 1;
                UMaterialExpressionTextureSampleParameter* Sample=bArray ? static_cast<UMaterialExpressionTextureSampleParameter*>(NewObject<UMaterialExpressionTextureSampleParameter2DArray>(Material)) : NewObject<UMaterialExpressionTextureSampleParameter2D>(Material); Sample->ParameterName=TEXT("CysfTexture"); Sample->Texture=DefaultTexture;
                Sample->SamplerType=SAMPLERTYPE_LinearColor; Sample->MipValueMode=TMVM_MipLevel; Sample->ConstMipValue=0; Sample->SamplerSource=SSM_FromTextureAsset; Sample->AutomaticViewMipBias=false;
                if (bArray) { auto* UV=NewObject<UMaterialExpressionTextureCoordinate>(Material); auto* Layer=NewObject<UMaterialExpressionScalarParameter>(Material); Layer->ParameterName=TEXT("CysfLayer"); Layer->DefaultValue=0; auto* Coords=NewObject<UMaterialExpressionAppendVector>(Material); Coords->A.Connect(0,UV); Coords->B.Connect(0,Layer); Sample->Coordinates.Connect(0,Coords); for (UMaterialExpression* E:TArray<UMaterialExpression*>{UV,Layer,Coords}) Material->GetExpressionCollection().AddExpression(E); }
                if (bMipped) { auto* Lod=NewObject<UMaterialExpressionScalarParameter>(Material); Lod->ParameterName=TEXT("CysfMip"); Lod->DefaultValue=0; Sample->MipValue.Connect(0,Lod); Material->GetExpressionCollection().AddExpression(Lod); }
                auto* Gain=NewObject<UMaterialExpressionScalarParameter>(Material); Gain->ParameterName=TEXT("CysfGain"); Gain->DefaultValue=1;
                auto* Product=NewObject<UMaterialExpressionMultiply>(Material); Product->A.Connect(0,Sample); Product->B.Connect(0,Gain);
                for (UMaterialExpression* Expression:TArray<UMaterialExpression*>{Sample,Gain,Product}) Material->GetExpressionCollection().AddExpression(Expression);
                Material->GetEditorOnlyData()->EmissiveColor.Connect(0,Product);
            }
            else if (bParameterized)
            {
                auto* Color=NewObject<UMaterialExpressionVectorParameter>(Material); Color->ParameterName=TEXT("CysfColor"); Color->DefaultValue=FLinearColor(.25f,.5f,.75f);
                auto* Gain=NewObject<UMaterialExpressionScalarParameter>(Material); Gain->ParameterName=TEXT("CysfGain"); Gain->DefaultValue=1;
                auto* Bias=NewObject<UMaterialExpressionVectorParameter>(Material); Bias->ParameterName=TEXT("CysfBias"); Bias->DefaultValue=FLinearColor(0,0,0);
                auto* Product=NewObject<UMaterialExpressionMultiply>(Material); Product->A.Connect(0,Color); Product->B.Connect(0,Gain);
                auto* Sum=NewObject<UMaterialExpressionAdd>(Material); Sum->A.Connect(0,Product); Sum->B.Connect(0,Bias);
                for (UMaterialExpression* Expression:TArray<UMaterialExpression*>{Color,Gain,Bias,Product,Sum}) Material->GetExpressionCollection().AddExpression(Expression);
                Material->GetEditorOnlyData()->EmissiveColor.Connect(0,Sum);
            }
            else
            {
                auto* Color = NewObject<UMaterialExpressionConstant3Vector>(Material);
                Color->Constant = FLinearColor(0.25f, 0.5f, 0.75f);
                Material->GetExpressionCollection().AddExpression(Color);
                Material->GetEditorOnlyData()->EmissiveColor.Connect(0, Color);
            }
            Material->PostEditChange();
            const FString File = FPaths::ProjectContentDir() / TEXT("CysfDemo") / (ObjectName+TEXT(".uasset"));
            IFileManager::Get().MakeDirectory(*FPaths::GetPath(File), true);
            FSavePackageArgs Args; Args.TopLevelFlags = RF_Public | RF_Standalone;
            if (!UPackage::SavePackage(Package, Material, *File, Args)) { Error = TEXT("Could not save the controlled demo material"); return false; }
        }
        else Material->PostEditChange();
        // Material caching can still be pending submission after FinishAllCompilation.
        Material->ForceRecompileForRendering(EMaterialShaderPrecompileMode::Synchronous);
        FAssetCompilingManager::Get().FinishAllCompilation();
        GShaderCompilingManager->FinishAllCompilation();
        const FString DebugRoot = GShaderCompilingManager->GetAbsoluteShaderDebugInfoDirectory();
        TArray<FString> Files; IFileManager::Get().FindFilesRecursive(Files, *DebugRoot, TEXT("*.usf"), true, false);
        TArray<TSharedPtr<FJsonValue>> Dumps;
        for (const FString& File : Files)
        {
            if (IFileManager::Get().GetTimeStamp(*File) < Started || !File.Contains(ObjectName)) continue;
            FString Code; FFileHelper::LoadFileToString(Code, *File);
            if (!Code.Contains(TEXT("/* BASE64_ENV\n"))) continue;
            const FString Name = FString::Printf(TEXT("dump-%05d.usf"), Dumps.Num());
            if (IFileManager::Get().Copy(*(Destination / Name), *File) != COPY_OK) continue;
            auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("file"), Name); Row->SetStringField(TEXT("origin"), File);
            Dumps.Add(MakeShared<FJsonValueObject>(Row));
        }
        auto Result = Catalog(); Result->SetStringField(TEXT("material"), AssetName);
        const auto* Resource = ActiveMaterialResource(Material);
        const auto* ShaderMap = Resource ? Resource->GetGameThreadShaderMap() : nullptr;
        if (ShaderMap)
        {
            const auto Shader = ShaderMap->GetShader(FShaderType::GetShaderTypeByName(bArray ? TEXT("FCysfMaterialArrayPS") : bTrilinear ? TEXT("FCysfMaterialTrilinearPS") : bMipped ? TEXT("FCysfMaterialMipPS") : bTextured ? TEXT("FCysfMaterialTexturePS") : TEXT("FCysfMaterialPreviewPS")),0);
            if (Shader.IsValid())
            {
                auto State = MakeShared<FJsonObject>(); State->SetStringField(TEXT("asset_path"), AssetName);
                State->SetStringField(TEXT("asset_sha256"),HashFile(FPackageName::LongPackageNameToFilename(AssetName,FPackageName::GetAssetPackageExtension())));
                const FString AssetFile=FPackageName::LongPackageNameToFilename(AssetName,FPackageName::GetAssetPackageExtension());
                if (IFileManager::Get().Copy(*(Destination/(ObjectName+TEXT(".uasset"))),*AssetFile)!=COPY_OK) { Error=TEXT("Could not snapshot controlled material asset"); return false; }
                State->SetStringField(TEXT("asset_file"),ObjectName+TEXT(".uasset"));
                if (bParameterized) State->SetObjectField(TEXT("input_suite"),DefaultMaterialInputs());
                if (bTextured) { State->SetObjectField(TEXT("input_suite"),bArray ? DefaultArrayInputs() : DefaultTextureInputs(bMipped,bTrilinear)); State->SetArrayField(TEXT("dependencies"),Dependencies); }
                State->SetStringField(TEXT("shader_output_hash"), Shader->GetOutputHash().ToString()); Result->SetObjectField(TEXT("material_context"),State);
            }
        }
        Result->SetArrayField(TEXT("debug_dumps"), Dumps); Result->SetBoolField(TEXT("outputs_validated"), false);
        Result->SetBoolField(TEXT("benchmarked"), false);
        Result->SetNumberField(TEXT("pixels"), 0); Result->SetStringField(TEXT("gpu"), GRHIAdapterName);
        Result->SetStringField(TEXT("scope"),TEXT("Controlled unlit material compilation capture only; no GPU output validation"));
        WriteJson(Destination / TEXT("material-capture.json"), Result);
        if (Dumps.IsEmpty()) Error = TEXT("Controlled material generated no fresh shader dumps");
        return !Dumps.IsEmpty();
    }
}
