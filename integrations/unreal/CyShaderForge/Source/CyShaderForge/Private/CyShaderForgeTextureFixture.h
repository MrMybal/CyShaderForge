#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"
#include "Math/Float16Color.h"
class UTexture;
class UTexture2D;
namespace CyShaderForge
{
    struct FTextureInput
    {
        FString Id, Texture;
        FVector2f Scale=FVector2f(1,1), Offset=FVector2f(0,0);
        float Gain=1;
        float Lod=0; bool Mipped=false, Trilinear=false;
        int32 Layer=0; bool Array=false;
        TSharedRef<FJsonObject> Json() const;
    };
    struct FTextureResource
    {
        UTexture* Asset=nullptr;
        int32 Width=0,Height=0,Layers=1;
        bool Wrap=false, Bilinear=false, Trilinear=false;
        int32 Mips=1; TArray<int32> MipOffsets;
        TArray<FFloat16Color> Pixels;
        FLinearColor Expected(const FTextureInput& Input,int32 X,int32 Y,const FIntPoint& Size) const;
    };
    TSharedRef<FJsonObject> DefaultTextureInputs(bool Mipped=false,bool Trilinear=false);
    bool PrepareTextureAssets(const FString& Destination,TArray<TSharedPtr<FJsonValue>>& Dependencies,UTexture2D*& Default,FString& Error,bool Mipped=false,bool Trilinear=false);
    bool ReadTextureInputs(const TSharedPtr<FJsonObject>& State,TArray<FTextureInput>& Inputs,FString& Error);
    bool LoadTextureResources(const TSharedPtr<FJsonObject>& State,const FString& Capture,TMap<FString,FTextureResource>& Resources,FString& Error);
}
