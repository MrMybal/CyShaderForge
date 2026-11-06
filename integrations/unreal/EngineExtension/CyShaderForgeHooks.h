// CyShaderForge RenderCore extension. MIT license, see repository LICENSE.
#pragma once
#include "CoreMinimal.h"
class FShaderCompileJob;
namespace CysfEngine
{
    // Preprocessing and cache-key construction run on concurrent compiler workers.
    DECLARE_TS_MULTICAST_DELEGATE_OneParam(FPreprocessed, FShaderCompileJob&);
    DECLARE_TS_MULTICAST_DELEGATE_OneParam(FShaderMapKey, FString&);
    RENDERCORE_API FPreprocessed& Preprocessed();
    RENDERCORE_API FShaderMapKey& ShaderMapKey();
    RENDERCORE_API void FinalizeCaptured(FShaderCompileJob& Job);
}
