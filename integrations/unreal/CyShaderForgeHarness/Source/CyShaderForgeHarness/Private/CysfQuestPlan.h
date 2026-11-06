#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"

struct FCysfQuestCamera
{
    FString Id;
    int32 Width=64,Height=64;
    FVector Location;
    FRotator Rotation;
    float Fov=60;
    int32 TemporalFrameIndex=-1; // Unspecified: renderer sequences advance normally.
};

struct FCysfQuestPlan
{
    TArray<FCysfQuestCamera> Cases;
    TSharedPtr<FJsonObject> Json;
    FString SHA256;
    bool HasRendering=false,MobileHDR=false,PostProcessing=true,ToneMapper=true;
    int32 BackbufferDitherBits=-1; // Unspecified: retain the engine's process setting.
};

FCysfQuestPlan CysfReadQuestPlan(const FString& Destination);
