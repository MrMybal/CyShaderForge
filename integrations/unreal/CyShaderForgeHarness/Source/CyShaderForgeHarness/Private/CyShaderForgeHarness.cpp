#include "CoreMinimal.h"
#include "Containers/Ticker.h"
#include "CysfQuestScene.h"
#include "CysfBufferCompute.h"
#include "CysfTextureCompute.h"
#include "CysfRuntimeOverride.h"
#include "Dom/JsonObject.h"
#include "GlobalShader.h"
#include "HAL/FileManager.h"
#include "Interfaces/IPluginManager.h"
#include "Misc/CommandLine.h"
#include "Misc/CoreDelegates.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "RenderGraphBuilder.h"
#include "RenderGraphUtils.h"
#include "RenderingThread.h"
#include "RHIGPUReadback.h"
#include "Serialization/JsonSerializer.h"
#include "ShaderCore.h"
#include "ShaderParameterStruct.h"

class FCysfRuntimeProbeCS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfRuntimeProbeCS);
    SHADER_USE_PARAMETER_STRUCT(FCysfRuntimeProbeCS,FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters,)
        SHADER_PARAMETER(uint32,Count)
        SHADER_PARAMETER_RDG_BUFFER_UAV(RWStructuredBuffer<uint>,Output)
    END_SHADER_PARAMETER_STRUCT()
};
IMPLEMENT_GLOBAL_SHADER(FCysfRuntimeProbeCS,"/Plugin/CyShaderForgeHarness/Private/RuntimeProbe.usf","MainCS",SF_Compute);

class FCyShaderForgeHarnessModule : public IModuleInterface
{
    FDelegateHandle InitHandle;
    FTSTicker::FDelegateHandle SceneTicker;
    void RunProbe()
    {
        if (CysfRunTextureCompute() || CysfRunBufferCompute())return;
        FString Destination;
        if (!FParse::Value(FCommandLine::Get(),TEXT("CysfRuntimeReport="),Destination)) return;
        Destination=FPaths::ConvertRelativePathToFull(Destination);
        const bool bRealRHI=GDynamicRHI && !GUsingNullRHI;
        TArray<TSharedPtr<FJsonValue>> Cases; bool bPassed=bRealRHI;
        FString ShaderHash;
        if (bRealRHI)
        for (const uint32 Count : {0u,1u,63u,64u,65u,257u,4097u})
        {
            constexpr uint32 Guard=64,Sentinel=0xcdcdcdcdu;
            const uint32 Elements=Count+Guard; TArray<uint32> Actual;
            ENQUEUE_RENDER_COMMAND(CysfRuntimeReadback)([&Actual,&ShaderHash,Count,Elements](FRHICommandListImmediate& Cmd)
            {
                FRHIGPUBufferReadback Readback(TEXT("CysfCookedRuntime")); FRDGBuilder Graph(Cmd);
                const auto Buffer=Graph.CreateBuffer(FRDGBufferDesc::CreateStructuredDesc(4,Elements),TEXT("CysfCookedRuntimeOutput"));
                auto* Parameters=Graph.AllocParameters<FCysfRuntimeProbeCS::FParameters>();
                Parameters->Count=Count; Parameters->Output=Graph.CreateUAV(Buffer);
                AddClearUAVPass(Graph,Parameters->Output,0xcdcdcdcdu);
                const TShaderMapRef<FCysfRuntimeProbeCS> Shader(GetGlobalShaderMap(GMaxRHIFeatureLevel));
                ShaderHash=Shader.GetResource()->GetShaderHash(Shader->GetResourceIndex()).ToString();
                FComputeShaderUtils::AddPass(Graph,RDG_EVENT_NAME("CyShaderForge cooked correctness"),Shader,Parameters,FIntVector(FMath::Max(1u,FMath::DivideAndRoundUp(Count,64u)),1,1));
                AddEnqueueCopyPass(Graph,&Readback,Buffer,Elements*4);
                Graph.Execute(); Cmd.SubmitCommandsAndFlushGPU(); Cmd.BlockUntilGPUIdle();
                Actual.SetNumUninitialized(Elements); const void* Bytes=Readback.Lock(Elements*4);
                FMemory::Memcpy(Actual.GetData(),Bytes,Elements*4); Readback.Unlock();
            });
            FlushRenderingCommands(); bool bCase=Actual.Num()==int32(Elements);
            for (uint32 I=0;I<Elements && bCase;++I) bCase=Actual[I]==(I<Count ? ((I*17u)^0x5a5au) : Sentinel);
            const FString File=FString::Printf(TEXT("runtime-%u.bin"),Count);
            IFileManager::Get().MakeDirectory(*Destination,true);
            bCase &= FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()),Actual.Num()*4),*(Destination/File));
            auto Row=MakeShared<FJsonObject>(); Row->SetNumberField(TEXT("count"),Count); Row->SetNumberField(TEXT("guard_elements"),Guard);
            Row->SetBoolField(TEXT("passed"),bCase); Row->SetStringField(TEXT("file"),File); Cases.Add(MakeShared<FJsonValueObject>(Row)); bPassed &= bCase;
        }
        auto Result=MakeShared<FJsonObject>(); Result->SetNumberField(TEXT("schemaVersion"),1);
        Result->SetBoolField(TEXT("passed"),bPassed); Result->SetBoolField(TEXT("real_rhi"),bRealRHI);
        Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString()); Result->SetStringField(TEXT("shader_type"),TEXT("FCysfRuntimeProbeCS"));
        Result->SetStringField(TEXT("output_hash"),ShaderHash); Result->SetArrayField(TEXT("cases"),Cases);
        Result->SetStringField(TEXT("gpu"),GRHIAdapterName); Result->SetNumberField(TEXT("vendor_id"),GRHIVendorId); Result->SetNumberField(TEXT("device_id"),GRHIDeviceId);
        Result->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion); Result->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion);
        Result->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate); Result->SetStringField(TEXT("backend"),bRealRHI ? GDynamicRHI->GetName() : TEXT("none"));
        Result->SetBoolField(TEXT("requires_cooked_data"),FPlatformProperties::RequiresCookedData()); Result->SetBoolField(TEXT("benchmarked"),false);
        FString Text; FJsonSerializer::Serialize(Result,TJsonWriterFactory<>::Create(&Text));
        IFileManager::Get().MakeDirectory(*Destination,true);
        const bool bSaved=FFileHelper::SaveStringToFile(Text,*(Destination/TEXT("runtime.json.pending")),FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) &&
            IFileManager::Get().Move(*(Destination/TEXT("runtime.json")),*(Destination/TEXT("runtime.json.pending")),false,true);
        FPlatformMisc::RequestExitWithStatus(false,bPassed && bSaved ? 0 : 1);
    }
public:
    void StartupModule() override
    {
        CysfInstallRuntimeOverride();
        const auto Plugin=IPluginManager::Get().FindPlugin(TEXT("CyShaderForgeHarness")); check(Plugin.IsValid());
        AddShaderSourceDirectoryMapping(TEXT("/Plugin/CyShaderForgeHarness"),Plugin->GetBaseDir()/TEXT("Shaders"));
        InitHandle=FCoreDelegates::OnPostEngineInit.AddRaw(this,&FCyShaderForgeHarnessModule::RunProbe);
        SceneTicker=FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateStatic(&CysfTickQuestScene));
    }
    void ShutdownModule() override { FCoreDelegates::OnPostEngineInit.Remove(InitHandle);FTSTicker::GetCoreTicker().RemoveTicker(SceneTicker);CysfRemoveRuntimeOverride(); }
};
IMPLEMENT_MODULE(FCyShaderForgeHarnessModule,CyShaderForgeHarness)
