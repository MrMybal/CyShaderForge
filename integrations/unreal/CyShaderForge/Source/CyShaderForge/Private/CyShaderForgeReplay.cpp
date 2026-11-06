#include "CyShaderForgeBridge.h"
#include "CyShaderForgeCompat.h"
#include "Dom/JsonObject.h"
#include "DynamicRHI.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformMisc.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "PipelineStateCache.h"
#include "RenderGraphBuilder.h"
#include "RenderGraphUtils.h"
#include "RenderingThread.h"
#include "RHIGPUReadback.h"
#include "ShaderParameterStruct.h"
#include "RHIShaderPlatform.h"

BEGIN_SHADER_PARAMETER_STRUCT(FCysfReplayParameters, )
    SHADER_PARAMETER_RDG_BUFFER_UAV(RWStructuredBuffer<uint>, Output)
END_SHADER_PARAMETER_STRUCT()

namespace CyShaderForge
{
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    FString HashFile(const FString&);

    bool ValidateGlobal(const FString& Capture, const FString& Candidate, const FString& Artifact,
        const FString& Compilation, const FString& Destination, FString& Error)
    {
        if (!GDynamicRHI || GUsingNullRHI) { Error = TEXT("Host validation requires a real RHI"); return false; }
        if (IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Choose a new validation directory"); return false; }
        const auto Manifest = ReadJson(Capture / TEXT("capture.json"));
        const auto Receipt = ReadJson(Compilation);
        if (!Manifest || !Receipt) { Error = TEXT("Capture or compilation receipt missing"); return false; }
        FString Encoding;
        if (!Receipt->TryGetStringField(TEXT("artifact_encoding"), Encoding) || Encoding != TEXT("uncompressed_rhi_shader_code_v1"))
        { Error = TEXT("Recompile this capture with the replay-capable plugin; old artifacts may be compressed"); return false; }
        const auto Selection = Manifest->GetObjectField(TEXT("selection"));
        FString Type;
        Selection->TryGetStringField(TEXT("shader_type"), Type);
        if ((Type != TEXT("FCysfSmokeCS") && Type != TEXT("FCysfRuntimeProbeCS")) || Selection->GetStringField(TEXT("family")) != TEXT("global") ||
            Selection->GetStringField(TEXT("stage")) != TEXT("compute") || Selection->GetStringField(TEXT("entry")) != TEXT("MainCS"))
        { Error = TEXT("controlled_global_v1 requires the FCysfSmokeCS global compute capture"); return false; }
        if (Manifest->GetStringField(TEXT("engine_version")) != FEngineVersion::Current().ToString() ||
            Receipt->GetStringField(TEXT("engine_version")) != FEngineVersion::Current().ToString() ||
            ShaderFormatToLegacyShaderPlatform(FName(*Selection->GetStringField(TEXT("shader_format")))) != GMaxRHIShaderPlatform)
        { Error = TEXT("Validation engine build/RHI shader platform differs from capture"); return false; }
        for (const auto& File : Manifest->GetObjectField(TEXT("files"))->Values)
        {
            if (FString(*File.Key).Contains(TEXT("..")) || FString(*File.Key).Contains(TEXT(":")) || FString(*File.Key).StartsWith(TEXT("/")) ||
                HashFile(Capture / FString(*File.Key)) != File.Value->AsString())
            { Error = TEXT("Validation capture hash/path mismatch"); return false; }
        }
        if (!Receipt->GetBoolField(TEXT("compiled")) || Receipt->GetStringField(TEXT("context_id")) != Manifest->GetStringField(TEXT("context_id")) ||
            Receipt->GetStringField(TEXT("candidate_sha256")) != HashFile(Candidate) || Receipt->GetStringField(TEXT("artifact_sha256")) != HashFile(Artifact))
        { Error = TEXT("Validation source/artifact identity differs from compilation"); return false; }
        const auto Bindings = Receipt->GetObjectField(TEXT("bindings"));
        const bool bLooseCount=Bindings->HasTypedField<EJson::Object>(TEXT("Count"));
        const bool bRootCount=Bindings->HasTypedField<EJson::Object>(TEXT("_RootShaderParameters"));
        if (Bindings->Values.Num()!=2 || bLooseCount==bRootCount || !Bindings->HasTypedField<EJson::Object>(TEXT("Output")))
        { Error=TEXT("Controlled compute requires one 4-byte scalar block (Count or _RootShaderParameters) and Output"); return false; }
        const auto CountBinding=Bindings->GetObjectField(bLooseCount ? TEXT("Count") : TEXT("_RootShaderParameters"));
        const auto OutputBinding = Bindings->GetObjectField(TEXT("Output"));
        if (CountBinding->GetNumberField(TEXT("buffer")) != 0 || CountBinding->GetNumberField(TEXT("base")) != 0 ||
            CountBinding->GetNumberField(TEXT("size")) != 4 || CountBinding->GetNumberField(TEXT("type")) != 0 ||
            OutputBinding->GetNumberField(TEXT("base")) != 0 || OutputBinding->GetNumberField(TEXT("size")) != 1 || OutputBinding->GetNumberField(TEXT("type")) != 4)
        { Error = TEXT("Unsupported controlled compute binding layout"); return false; }
        TArray<uint8> Code;
        if (!FFileHelper::LoadFileToArray(Code, *Artifact) || Code.IsEmpty()) { Error = TEXT("Missing shader code"); return false; }
        FCompiledShaderHash Hash; Hash.FromString(Receipt->GetStringField(TEXT("output_hash")));
        IFileManager::Get().MakeDirectory(*Destination, true);
        TArray<TSharedPtr<FJsonValue>> Cases; bool bAllPassed = true;
        constexpr uint32 Guard = 64, Sentinel = 0xcdcdcdcdu;
        for (const uint32 Count : {0u, 1u, 63u, 64u, 65u, 257u, 4097u})
        {
            TArray<uint32> Actual; bool bCreated = false;
            const uint32 Elements = Count + Guard, Groups = FMath::Max(1u, FMath::DivideAndRoundUp(Count, 64u));
            ENQUEUE_RENDER_COMMAND(CysfReplayGlobal)([&Code, Hash, Count, Elements, Groups, &Actual, &bCreated](FRHICommandListImmediate& RHICmdList)
            {
                const FComputeShaderRHIRef Shader = RHICreateComputeShader(Code, Hash);
                if (!Shader) return;
                bCreated = true;
                FRHIGPUBufferReadback Readback(TEXT("CysfVariantReadback")); FRDGBuilder Graph(RHICmdList);
                const FRDGBufferRef Buffer = Graph.CreateBuffer(FRDGBufferDesc::CreateStructuredDesc(sizeof(uint32), Elements), TEXT("CysfVariantOutput"));
                auto* Parameters = Graph.AllocParameters<FCysfReplayParameters>(); Parameters->Output = Graph.CreateUAV(Buffer);
                AddClearUAVPass(Graph, Parameters->Output, Sentinel);
                Graph.AddPass(RDG_EVENT_NAME("CyShaderForge candidate correctness"), Parameters, ERDGPassFlags::Compute,
                    [Parameters, Shader, Count, Groups](FRHIComputeCommandList& Cmd)
                    {
                        SetComputePipelineState(Cmd, Shader);
                        auto& Batched = Cmd.GetScratchShaderParameters();
                        Batched.SetShaderParameter(0, 0, sizeof(uint32), &Count);
                        Batched.SetUAVParameter(0, Parameters->Output->GetRHI());
                        Cmd.SetBatchedShaderParameters(Shader, Batched); Cmd.DispatchComputeShader(Groups, 1, 1);
                    });
                AddEnqueueCopyPass(Graph, &Readback, Buffer, Elements * sizeof(uint32));
                Graph.Execute(); RHICmdList.SubmitCommandsAndFlushGPU(); RHICmdList.BlockUntilGPUIdle();
                Actual.SetNumUninitialized(Elements);
                const void* Data = Readback.Lock(Elements * sizeof(uint32));
                FMemory::Memcpy(Actual.GetData(), Data, Elements * sizeof(uint32)); Readback.Unlock();
            });
            FlushRenderingCommands();
            uint32 Failures = 0; TArray<TSharedPtr<FJsonValue>> First;
            if (!bCreated || Actual.Num() != int32(Elements)) ++Failures;
            for (uint32 Index = 0; Index < uint32(Actual.Num()); ++Index)
            {
                const uint32 Expected = Index < Count ? ((Index * 17u) ^ 0x5a5au) : Sentinel;
                if (Actual[Index] != Expected)
                {
                    ++Failures;
                    if (First.Num() < 8)
                    {
                        auto Mismatch = MakeShared<FJsonObject>(); Mismatch->SetNumberField(TEXT("index"), Index);
                        Mismatch->SetNumberField(TEXT("expected"), Expected); Mismatch->SetNumberField(TEXT("actual"), Actual[Index]);
                        First.Add(MakeShared<FJsonValueObject>(Mismatch));
                    }
                }
            }
            const FString File = FString::Printf(TEXT("count-%u.bin"), Count);
            if (!FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()), Actual.Num() * sizeof(uint32)), *(Destination / File)))
            { Error = TEXT("Could not save host readback"); return false; }
            auto Case = MakeShared<FJsonObject>(); Case->SetStringField(TEXT("id"), FString::Printf(TEXT("count-%u"), Count));
            Case->SetNumberField(TEXT("count"), Count); Case->SetNumberField(TEXT("groups_x"), Groups); Case->SetNumberField(TEXT("guard_elements"), Guard);
            Case->SetBoolField(TEXT("passed"), Failures == 0); Case->SetNumberField(TEXT("failed_elements"), Failures);
            Case->SetArrayField(TEXT("first_mismatches"), First); Case->SetStringField(TEXT("output"), File);
            Case->SetStringField(TEXT("sha256"), HashFile(Destination / File)); Cases.Add(MakeShared<FJsonValueObject>(Case));
            bAllPassed &= Failures == 0;
        }
        auto Hardware = MakeShared<FJsonObject>(); Hardware->SetStringField(TEXT("name"), GRHIAdapterName);
        Hardware->SetNumberField(TEXT("vendor_id"), GRHIVendorId); Hardware->SetNumberField(TEXT("device_id"), GRHIDeviceId);
        Hardware->SetStringField(TEXT("driver_version"), GRHIAdapterInternalDriverVersion);
        Hardware->SetStringField(TEXT("user_driver_version"), GRHIAdapterUserDriverVersion); Hardware->SetStringField(TEXT("driver_date"), GRHIAdapterDriverDate);
        auto Result = MakeShared<FJsonObject>(); Result->SetNumberField(TEXT("schemaVersion"), 1);
        Result->SetStringField(TEXT("workload_id"), Type==TEXT("FCysfRuntimeProbeCS") ? TEXT("controlled_runtime_global_v1") : TEXT("controlled_global_v1")); Result->SetArrayField(TEXT("cases"), Cases);
        Result->SetBoolField(TEXT("outputs_validated"), bAllPassed); Result->SetBoolField(TEXT("benchmarked"), false);
        Result->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString()); Result->SetObjectField(TEXT("hardware"), Hardware);
        Result->SetStringField(TEXT("backend"), GDynamicRHI->GetName()); Result->SetStringField(TEXT("os"), FPlatformMisc::GetOSVersion());
        Result->SetStringField(TEXT("plugin_sha256"), HashFile(FModuleManager::Get().GetModuleFilename(TEXT("CyShaderForge"))));
        Result->SetStringField(TEXT("context_id"), Manifest->GetStringField(TEXT("context_id")));
        Result->SetStringField(TEXT("candidate_sha256"), Receipt->GetStringField(TEXT("candidate_sha256")));
        Result->SetStringField(TEXT("artifact_sha256"), Receipt->GetStringField(TEXT("artifact_sha256")));
        Result->SetStringField(TEXT("reference"), TEXT("Independent uint32 CPU formula and unchanged guard sentinels"));
        Result->SetStringField(TEXT("conditions"), TEXT("Correctness-only isolated commandlet; clocks, power, thermals and external workloads uncontrolled"));
        Result->SetStringField(TEXT("scope"), TEXT("Controlled Global compute CPU oracle only; cooked runtime and complete game behavior are checked separately"));
        return WriteJson(Destination / TEXT("validation.json"), Result);
    }
}
