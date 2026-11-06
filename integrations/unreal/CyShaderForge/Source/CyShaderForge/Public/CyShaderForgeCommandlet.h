#pragma once
#include "Commandlets/Commandlet.h"
#include "CyShaderForgeCommandlet.generated.h"

// The commandlet runs compiler and renderer work in an isolated editor process.
UCLASS()
class CYSHADERFORGE_API UCyShaderForgeCommandlet : public UCommandlet
{
    GENERATED_BODY()
public:
    UCyShaderForgeCommandlet();
    virtual int32 Main(const FString& Params) override;
};
