#include "CyShaderForgeCommandlet.h"
#include "CyShaderForgeBridge.h"
#include "AssetCompilingManager.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "Materials/Material.h"
#include "Materials/MaterialInterface.h"
#include "MaterialShaderPrecompileMode.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/CommandLine.h"
#include "Misc/Paths.h"
#include "ShaderCompiler.h"
#include "RenderingThread.h"

namespace CyShaderForge { bool WriteJson(const FString&, const TSharedRef<FJsonObject>&); }

UCyShaderForgeCommandlet::UCyShaderForgeCommandlet()
{
    // AllocateScene otherwise creates FNULLSceneInterface even with a real RHI and
    // -AllowCommandletRendering. Resource-only fixture draws did not require a scene.
    IsClient = FParse::Param(FCommandLine::Get(),TEXT("AllowCommandletRendering"));
    IsServer = false; IsEditor = true; LogToConsole = true;
}
int32 UCyShaderForgeCommandlet::Main(const FString& Params)
{
    FString Action, Destination, Error, Capture, Candidate, Type, Source, Format, Stage, Entry, Family, Material, VertexFactory, Pipeline;
    int32 Permutation = 0; FParse::Value(*Params, TEXT("Permutation="), Permutation);
    FParse::Value(*Params, TEXT("VertexFactory="), VertexFactory);
    FParse::Value(*Params, TEXT("Pipeline="), Pipeline);
    FParse::Value(*Params, TEXT("Action="), Action); FParse::Value(*Params, TEXT("Destination="), Destination);
    FParse::Value(*Params, TEXT("Capture="), Capture); FParse::Value(*Params, TEXT("Candidate="), Candidate);
    FParse::Value(*Params, TEXT("Type="), Type); FParse::Value(*Params, TEXT("Source="), Source);
    FParse::Value(*Params, TEXT("Format="), Format); FParse::Value(*Params, TEXT("Stage="), Stage);
    FParse::Value(*Params, TEXT("Entry="), Entry); FParse::Value(*Params, TEXT("Family="), Family);
    FParse::Value(*Params, TEXT("Material="), Material);
    FString Artifact, Compilation;
    FParse::Value(*Params, TEXT("Artifact="), Artifact); FParse::Value(*Params, TEXT("Compilation="), Compilation);
    if (Destination.IsEmpty()) { UE_LOG(LogTemp, Error, TEXT("CyShaderForge requires -Destination=<new directory>")); return 1; }
    Destination = FPaths::ConvertRelativePathToFull(Destination);
    bool bSuccess = false;
    if (Action == TEXT("Catalog"))
    {
        IFileManager::Get().MakeDirectory(*Destination, true);
        bSuccess = CyShaderForge::WriteJson(Destination / TEXT("catalog.json"), CyShaderForge::Catalog());
    }
    else if (Action == TEXT("ExportGlobal"))
    {
        bSuccess = CyShaderForge::ExportGlobal(Type, Permutation, Destination, Error, Format);
    }
    else if (Action == TEXT("ImportDebug")) bSuccess = CyShaderForge::ImportDebugDump(Source, Format, Stage, Entry, Family, Type, VertexFactory, Permutation, Destination, Error, Pipeline);
    else if (Action == TEXT("Compile")) bSuccess = CyShaderForge::CompileCapture(Capture, Candidate, Destination, Error);
    else if (Action == TEXT("CompileBatch")) bSuccess = CyShaderForge::CompileBatch(Source, Destination, Error);
    else if (Action == TEXT("InspectAssets")) bSuccess = CyShaderForge::InspectAssets(Source, Destination, Error);
    else if (Action == TEXT("CaptureMaterialTarget")) bSuccess = CyShaderForge::CaptureMaterialTarget(Source, Destination, Error);
    else if (Action == TEXT("Smoke")) bSuccess = CyShaderForge::Smoke(Destination, Error);
    else if (Action == TEXT("SceneFixture")) bSuccess = CyShaderForge::SceneFixture(Destination, Error);
    else if (Action == TEXT("LitSceneFixture")) bSuccess = CyShaderForge::SceneFixture(Destination, Error,TEXT("lit"));
    else if (Action == TEXT("PostProcessSceneFixture")) bSuccess = CyShaderForge::SceneFixture(Destination, Error,TEXT("post_process"));
    else if (Action == TEXT("PostProcessUVSceneFixture")) bSuccess = CyShaderForge::SceneFixture(Destination, Error,TEXT("post_process_uv"));
    else if (Action == TEXT("CaptureScene")) bSuccess = CyShaderForge::CaptureScene(Source, Destination, Error);
    else if (Action == TEXT("RenderScene")) bSuccess = CyShaderForge::RenderScene(Source, Destination, Error);
    else if (Action == TEXT("MaterialSmoke")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error);
    else if (Action == TEXT("MaterialFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false);
    else if (Action == TEXT("MaterialParametersFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false, true);
    else if (Action == TEXT("MaterialArrayFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false, false, true, false, false, true);
    else if (Action == TEXT("MaterialTrilinearFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false, false, true, true, true);
    else if (Action == TEXT("MaterialMipFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false, false, true, true);
    else if (Action == TEXT("MaterialTextureFixture")) bSuccess = CyShaderForge::MaterialSmoke(Destination, Error, false, false, true);
    else if (Action == TEXT("ValidateGlobal")) bSuccess = CyShaderForge::ValidateGlobal(Capture, Candidate, Artifact, Compilation, Destination, Error);
    else if (Action == TEXT("ValidateRaster")) bSuccess = CyShaderForge::ValidateRaster(Capture, Candidate, Artifact, Compilation, Destination, Error);
    else if (Action == TEXT("CaptureMaterial"))
    {
        // Debug artifacts are an official stock-engine path, including generated Material.ush and VF permutations.
        auto* Dump = IConsoleManager::Get().FindConsoleVariable(TEXT("r.DumpShaderDebugInfo"));
        if (Dump) Dump->Set(1, ECVF_SetByCode);
        const FDateTime Started = FDateTime::UtcNow();
        UMaterialInterface* Asset = LoadObject<UMaterialInterface>(nullptr, *Material);
        if (!Asset) Error = TEXT("Material asset could not be loaded");
        else
        {
            Asset->GetMaterial()->PostEditChange();
            Asset->GetMaterial()->ForceRecompileForRendering(EMaterialShaderPrecompileMode::Synchronous);
            FAssetCompilingManager::Get().FinishAllCompilation();
            GShaderCompilingManager->FinishAllCompilation();
            IFileManager::Get().MakeDirectory(*Destination, true);
            const FString DebugRoot = GShaderCompilingManager->GetAbsoluteShaderDebugInfoDirectory();
            TArray<FString> Files; IFileManager::Get().FindFilesRecursive(Files, *DebugRoot, TEXT("*.usf"), true, false);
            TArray<TSharedPtr<FJsonValue>> Dumps;
            for (const FString& File : Files)
            {
                if (IFileManager::Get().GetTimeStamp(*File) < Started) continue;
                FString Code; FFileHelper::LoadFileToString(Code, *File);
                if (!Code.Contains(TEXT("/* BASE64_ENV\n"))) continue;
                const FString Name = FString::Printf(TEXT("dump-%05d.usf"), Dumps.Num());
                if (IFileManager::Get().Copy(*(Destination / Name), *File) != COPY_OK) continue;
                auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("file"), Name); Row->SetStringField(TEXT("origin"), File);
                Dumps.Add(MakeShared<FJsonValueObject>(Row));
            }
            auto Index = CyShaderForge::Catalog(); Index->SetStringField(TEXT("material"), Material);
            Index->SetArrayField(TEXT("debug_dumps"), Dumps); Index->SetBoolField(TEXT("outputs_validated"), false);
            bSuccess = Dumps.Num() > 0 && CyShaderForge::WriteJson(Destination / TEXT("material-capture.json"), Index);
            if (!bSuccess) Error = TEXT("No fresh debug dumps were generated for this material; check shader-cache and debug settings");
        }
    }
    else Error = TEXT("Unknown action: Catalog, ExportGlobal, CaptureMaterial, ImportDebug, Compile or Smoke required");
    // Editor startup may still be preprocessing default-material jobs when a short
    // workload completes. Drain them before engine shutdown can unload their compiler
    // modules; cancelling pending SubmitJob tasks during teardown can race that unload.
    FAssetCompilingManager::Get().FinishAllCompilation();
    if (GShaderCompilingManager) GShaderCompilingManager->FinishAllCompilation();
    FlushRenderingCommands();
    if (!bSuccess) { UE_LOG(LogTemp, Error, TEXT("CyShaderForge: %s"), *Error); }
    else { UE_LOG(LogTemp, Display, TEXT("CyShaderForge: %s -> %s"), *Action, *Destination); }
    return bSuccess ? 0 : 1;
}
