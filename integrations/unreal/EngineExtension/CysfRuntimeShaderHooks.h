// CyShaderForge optional runtime qualification hook. MIT license.
#pragma once
#include "CoreMinimal.h"
#include "RHIResources.h"

namespace CysfRuntime
{
    // Opt-in development harnesses can supply a shader for one cooked content hash.
    // An empty result preserves ordinary library creation. Production cook is unchanged.
    DECLARE_TS_MULTICAST_DELEGATE_TwoParams(FCookedShader, const FString&, TRefCountPtr<FRHIShader>&);
    RENDERCORE_API FCookedShader& CookedShader();
}
