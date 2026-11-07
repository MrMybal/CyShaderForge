#pragma once
#include "CoreMinimal.h"

class FShaderCompileJob;
class FJsonObject;

/** No Unreal types cross the on-disk exchange boundary. Safe to call for any shader job family. */
namespace CyShaderForge
{
    CYSHADERFORGE_API TSharedRef<FJsonObject> Catalog();
    CYSHADERFORGE_API bool CaptureJob(FShaderCompileJob& Job, const FString& Destination, FString& Error, bool bBeforeStrip=false);
    CYSHADERFORGE_API bool CompileCapture(const FString& Capture, const FString& Candidate, const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool CompileBatch(const FString& Plan, const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool ExportGlobal(const FString& Type, int32 Permutation, const FString& Destination, FString& Error, const FString& Format = FString());
    CYSHADERFORGE_API bool ImportDebugDump(const FString& Source, const FString& Format, const FString& Stage, const FString& Entry, const FString& Family, const FString& Type, const FString& VertexFactory, int32 Permutation, const FString& Destination, FString& Error, const FString& Pipeline = FString());
    CYSHADERFORGE_API bool Smoke(const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool MaterialSmoke(const FString& Destination, FString& Error, bool bRenderPreview = true, bool bParameterized = false, bool bTextured = false, bool bMipped = false, bool bTrilinear = false, bool bArray = false);
    CYSHADERFORGE_API bool ValidateGlobal(const FString& Capture, const FString& Candidate, const FString& Artifact, const FString& Compilation, const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool ValidateRaster(const FString& Capture, const FString& Candidate, const FString& Artifact, const FString& Compilation, const FString& Destination, FString& Error);
    CYSHADERFORGE_API void InstallHooks();
    CYSHADERFORGE_API bool SceneFixture(const FString& Destination, FString& Error, const FString& Kind = TEXT("surface"));
    CYSHADERFORGE_API bool CaptureScene(const FString& Plan, const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool RenderScene(const FString& Request, const FString& Destination, FString& Error);
    CYSHADERFORGE_API void RemoveHooks();
    CYSHADERFORGE_API bool HasEngineHooks();
    CYSHADERFORGE_API bool InspectAssets(const FString& Plan, const FString& Destination, FString& Error);
    CYSHADERFORGE_API bool CaptureMaterialTarget(const FString& Plan, const FString& Destination, FString& Error);
}
