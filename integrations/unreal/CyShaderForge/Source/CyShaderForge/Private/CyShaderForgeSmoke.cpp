#include "CyShaderForgeBridge.h"
#include "Dom/JsonObject.h"
#include "GlobalShader.h"
#include "Misc/FileHelper.h"
#include "RenderGraphBuilder.h"
#include "RenderGraphUtils.h"
#include "RenderingThread.h"
#include "RHIGPUReadback.h"
#include "ShaderParameterStruct.h"

class FCysfSmokeCS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfSmokeCS);
    SHADER_USE_PARAMETER_STRUCT(FCysfSmokeCS, FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters, )
        SHADER_PARAMETER(uint32, Count)
        SHADER_PARAMETER_RDG_BUFFER_UAV(RWStructuredBuffer<uint>, Output)
    END_SHADER_PARAMETER_STRUCT()
    static bool ShouldCompilePermutation(const FGlobalShaderPermutationParameters& Parameters)
    {
        return EnumHasAllFlags(Parameters.Flags, EShaderPermutationFlags::HasEditorOnlyData);
    }
};
IMPLEMENT_GLOBAL_SHADER(FCysfSmokeCS, "/Plugin/CyShaderForge/Private/Smoke.usf", "MainCS", SF_Compute);

namespace CyShaderForge
{
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    bool Smoke(const FString& Destination, FString& Error)
    {
        if (!GDynamicRHI || GUsingNullRHI) { Error = TEXT("Smoke requires -AllowCommandletRendering and a real D3D12/Vulkan RHI"); return false; }
        if (!ExportGlobal(TEXT("FCysfSmokeCS"), 0, Destination / TEXT("global"), Error)) return false;
        TArray<TSharedPtr<FJsonValue>> Cases;
        for (const uint32 Count : {1u, 63u, 64u, 65u, 257u})
        {
            TArray<uint32> Actual;
            ENQUEUE_RENDER_COMMAND(CysfGlobalSmoke)([Count, &Actual](FRHICommandListImmediate& RHICmdList)
            {
                FRHIGPUBufferReadback Readback(TEXT("CysfSmokeReadback"));
                FRDGBuilder Graph(RHICmdList);
                auto* Parameters = Graph.AllocParameters<FCysfSmokeCS::FParameters>();
                const FRDGBufferRef Buffer = Graph.CreateBuffer(FRDGBufferDesc::CreateStructuredDesc(sizeof(uint32), Count), TEXT("CysfSmokeOutput"));
                Parameters->Count = Count; Parameters->Output = Graph.CreateUAV(Buffer);
                TShaderMapRef<FCysfSmokeCS> Shader(GetGlobalShaderMap(GMaxRHIFeatureLevel));
                FComputeShaderUtils::AddPass(Graph, RDG_EVENT_NAME("CyShaderForge controlled validation"), Shader, Parameters, FIntVector(FMath::DivideAndRoundUp(Count, 64u), 1, 1));
                AddEnqueueCopyPass(Graph, &Readback, Buffer, Count * sizeof(uint32));
                Graph.Execute(); RHICmdList.SubmitCommandsAndFlushGPU(); RHICmdList.BlockUntilGPUIdle();
                Actual.SetNumUninitialized(Count);
                const void* Data = Readback.Lock(Count * sizeof(uint32));
                FMemory::Memcpy(Actual.GetData(), Data, Count * sizeof(uint32)); Readback.Unlock();
            });
            FlushRenderingCommands();
            bool bPassed = Actual.Num() == int32(Count);
            for (uint32 Index = 0; Index < Count && bPassed; ++Index) bPassed &= Actual[Index] == ((Index * 17u) ^ 0x5a5au);
            auto Case = MakeShared<FJsonObject>(); Case->SetNumberField(TEXT("count"), Count); Case->SetBoolField(TEXT("passed"), bPassed);
            Cases.Add(MakeShared<FJsonValueObject>(Case));
            FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()), Actual.Num() * sizeof(uint32)), *(Destination / FString::Printf(TEXT("global-%u.bin"), Count)));
            if (!bPassed) { Error = TEXT("Global compute output differs from the independent CPU formula"); return false; }
        }
        auto Result = MakeShared<FJsonObject>(); Result->SetArrayField(TEXT("cases"), Cases);
        Result->SetBoolField(TEXT("outputs_validated"), true); Result->SetBoolField(TEXT("benchmarked"), false);
        Result->SetStringField(TEXT("gpu"), GRHIAdapterName); Result->SetStringField(TEXT("rhi"), GDynamicRHI->GetName());
        Result->SetStringField(TEXT("scope"), TEXT("FCysfSmokeCS only; no general shader or scene equivalence claim"));
        return WriteJson(Destination / TEXT("smoke.json"), Result);
    }
}
