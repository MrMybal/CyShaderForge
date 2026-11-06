#pragma once
#include "CoreMinimal.h"
#include "Shader.h"

class FJsonObject;

namespace CyShaderForge
{
    /** Project/engine plugins owning non-Global/non-Material shader maps may expose their
     * render-thread shader references through this extension. Keep the owning map alive
     * until the isolated worker finishes. Register/unregister on the game thread.
     * Plan assets must be declared in additional_packages; no core Python dependency on UE.
     */
    DECLARE_DELEGATE_RetVal_FourParams(bool,FSceneShaderResolver,const FJsonObject&,const FJsonObject&,TShaderRef<FShader>&,FString&);
    CYSHADERFORGE_API bool RegisterSceneShaderResolver(FName Id,FSceneShaderResolver Resolver);
    CYSHADERFORGE_API void UnregisterSceneShaderResolver(FName Id);
}
