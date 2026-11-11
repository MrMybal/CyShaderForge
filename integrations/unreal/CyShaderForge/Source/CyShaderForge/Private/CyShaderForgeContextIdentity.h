#pragma once
#include "CoreMinimal.h"

struct FShaderCompilerInput;

namespace CyShaderForge
{
    inline constexpr const TCHAR* ContextIdentityCodec = TEXT("cysf-ue-input-v2");
    FString BuildContextIdentity(const FShaderCompilerInput& Input, const FString& ShaderType,
        const FString& VertexFactory, int32 Permutation, uint32 FormatVersion, const FString& Source);
}
