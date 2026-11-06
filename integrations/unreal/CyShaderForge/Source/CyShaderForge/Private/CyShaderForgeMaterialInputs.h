#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"

namespace CyShaderForge
{
    struct FMaterialInput
    {
        FString Id;
        FLinearColor Color, Bias;
        float Gain = 1;
        TSharedRef<FJsonObject> Json() const;
        FLinearColor Expected() const;
    };
    TSharedRef<FJsonObject> DefaultMaterialInputs();
    bool ReadMaterialInputs(const TSharedPtr<FJsonObject>& State, TArray<FMaterialInput>& Inputs, FString& Error);
}
