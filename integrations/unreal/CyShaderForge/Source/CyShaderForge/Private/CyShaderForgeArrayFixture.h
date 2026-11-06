#pragma once
#include "CyShaderForgeTextureFixture.h"
namespace CyShaderForge
{
    TSharedRef<FJsonObject> DefaultArrayInputs();
    bool PrepareArrayAssets(const FString& Destination,TArray<TSharedPtr<FJsonValue>>& Dependencies,UTexture*& Default,FString& Error);
    bool ReadArrayInputs(const TSharedPtr<FJsonObject>& State,TArray<FTextureInput>& Inputs,FString& Error);
    bool LoadArrayResources(const TSharedPtr<FJsonObject>& State,const FString& Capture,TMap<FString,FTextureResource>& Resources,FString& Error);
}
