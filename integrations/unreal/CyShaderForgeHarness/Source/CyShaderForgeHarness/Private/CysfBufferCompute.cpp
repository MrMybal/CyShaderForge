#include "CysfBufferCompute.h"
#include "CoreMinimal.h"
#include "CysfRuntimeOverride.h"
#include "Dom/JsonObject.h"
#include "GlobalShader.h"
#include "HAL/FileManager.h"
#include "Misc/CommandLine.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "RenderGraphBuilder.h"
#include "RenderGraphUtils.h"
#include "RenderingThread.h"
#include "RHIGPUReadback.h"
#include "Serialization/JsonSerializer.h"
#include "ShaderParameterStruct.h"
#include "openssl/sha.h"

class FCysfBufferProbeCS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfBufferProbeCS);
    SHADER_USE_PARAMETER_STRUCT(FCysfBufferProbeCS,FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters,)
        SHADER_PARAMETER(uint32,Count)
        SHADER_PARAMETER(uint32,Multiplier)
        SHADER_PARAMETER(uint32,Addend)
        SHADER_PARAMETER(uint32,XorMask)
        SHADER_PARAMETER_RDG_BUFFER_SRV(StructuredBuffer<uint>,Input)
        SHADER_PARAMETER_RDG_BUFFER_UAV(RWStructuredBuffer<uint>,Output)
    END_SHADER_PARAMETER_STRUCT()
};
IMPLEMENT_GLOBAL_SHADER(FCysfBufferProbeCS,"/Plugin/CyShaderForgeHarness/Private/BufferProbe.usf","MainCS",SF_Compute);

namespace
{
uint32 U32(const TSharedPtr<FJsonValue>& Value)
{
    checkf(Value.IsValid() && Value->Type==EJson::Number,TEXT("Expected a uint32 number"));
    const double Number=Value->AsNumber();
    checkf(FMath::IsFinite(Number) && Number>=0. && Number<=4294967295. && Number==double(uint32(Number)),TEXT("Invalid uint32"));
    return uint32(Number);
}
void Keys(const TSharedPtr<FJsonObject>& Object,std::initializer_list<const TCHAR*> Names)
{
    checkf(Object.IsValid() && Object->Values.Num()==int32(Names.size()),TEXT("Unexpected compute plan fields"));
    for (const TCHAR* Name:Names)checkf(Object->HasField(Name),TEXT("Missing compute plan field"));
}
}

bool CysfRunBufferCompute()
{
    FString Destination;
    if (!FParse::Value(FCommandLine::Get(),TEXT("CysfBufferReport="),Destination))return false;
    Destination=FPaths::ConvertRelativePathToFull(Destination);FPaths::NormalizeFilename(Destination);
    FString File;checkf(FParse::Value(FCommandLine::Get(),TEXT("CysfComputePlan="),File),TEXT("Buffer compute requires a declared plan"));
    File=FPaths::ConvertRelativePathToFull(File);FPaths::NormalizeFilename(File);
    checkf(File==Destination/TEXT("compute-plan.json"),TEXT("Compute plan must belong to this qualification trial"));
    TArray<uint8> PlanBytes;FString Text;TSharedPtr<FJsonObject> Plan;
    const int64 Size=IFileManager::Get().FileSize(*File);
    checkf(Size>0 && Size<=4*1024*1024 && FFileHelper::LoadFileToArray(PlanBytes,*File) && FFileHelper::LoadFileToString(Text,*File),TEXT("Missing or oversized compute plan"));
    uint8 Hash[SHA256_DIGEST_LENGTH];SHA256(PlanBytes.GetData(),PlanBytes.Num(),Hash);
    const FString PlanHash=BytesToHex(Hash,SHA256_DIGEST_LENGTH).ToLower();
    checkf(FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text),Plan) && Plan.IsValid(),TEXT("Invalid compute plan"));
    Keys(Plan,{TEXT("schemaVersion"),TEXT("kind"),TEXT("cases")});
    checkf(U32(Plan->TryGetField(TEXT("schemaVersion")))==1 && Plan->GetStringField(TEXT("kind"))==TEXT("CyShaderForge.UnrealBufferComputePlan"),TEXT("Unknown compute plan"));
    const auto& Requested=Plan->GetArrayField(TEXT("cases"));checkf(Requested.Num()>0 && Requested.Num()<=16,TEXT("Expected 1 through 16 compute cases"));
    struct FCase {FString Id;TArray<uint32> Input;uint32 Multiplier,Addend,XorMask;};
    TArray<FCase> Inputs;TSet<FString> Names;int64 Total=0;
    for (const auto& Value:Requested)
    {
        const auto Row=Value->AsObject();Keys(Row,{TEXT("id"),TEXT("inputs"),TEXT("multiplier"),TEXT("addend"),TEXT("xor_mask")});FCase Case;
        Case.Id=Row->GetStringField(TEXT("id"));checkf(Case.Id.Len()>0 && Case.Id.Len()<=64 && !Names.Contains(Case.Id.ToLower()),TEXT("Invalid compute case id"));
        for (TCHAR C:Case.Id)checkf((C>='A' && C<='Z') || (C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-',TEXT("Invalid compute case id character"));
        Names.Add(Case.Id.ToLower());
        const auto& Values=Row->GetArrayField(TEXT("inputs"));checkf(Values.Num()<=65536,TEXT("Compute input exceeds 65536 elements"));
        Total+=Values.Num();checkf(Total<=262144,TEXT("Compute plan input budget exceeded"));
        for (const auto& Input:Values)Case.Input.Add(U32(Input));
        Case.Multiplier=U32(Row->TryGetField(TEXT("multiplier")));Case.Addend=U32(Row->TryGetField(TEXT("addend")));Case.XorMask=U32(Row->TryGetField(TEXT("xor_mask")));Inputs.Add(MoveTemp(Case));
    }
    const bool Real=GDynamicRHI && !GUsingNullRHI;bool Passed=Real;TArray<TSharedPtr<FJsonValue>> Cases;FString ResidentHash,ExecutedHash;
    if (Real)for (const FCase& Case:Inputs)
    {
        const uint32 Count=Case.Input.Num(),Elements=Count+64;TArray<uint32> Actual;
        ENQUEUE_RENDER_COMMAND(CysfBufferReadback)([&Actual,&ResidentHash,&ExecutedHash,&Case,Count,Elements](FRHICommandListImmediate& Cmd)
        {
            FRHIGPUBufferReadback Readback(TEXT("CysfBufferCompute"));FRDGBuilder Graph(Cmd);
            TArray<uint32> Data=Case.Input;if (Data.IsEmpty())Data.Add(0);
            const auto Input=CreateStructuredBuffer(Graph,TEXT("CysfBufferInput"),sizeof(uint32),Data.Num(),Data.GetData(),Data.Num()*sizeof(uint32));
            const auto Output=Graph.CreateBuffer(FRDGBufferDesc::CreateStructuredDesc(4,Elements),TEXT("CysfBufferOutput"));
            auto* Parameters=Graph.AllocParameters<FCysfBufferProbeCS::FParameters>();
            Parameters->Count=Count;Parameters->Multiplier=Case.Multiplier;Parameters->Addend=Case.Addend;Parameters->XorMask=Case.XorMask;
            Parameters->Input=Graph.CreateSRV(Input);Parameters->Output=Graph.CreateUAV(Output);AddClearUAVPass(Graph,Parameters->Output,0xcdcdcdcdu);
            const TShaderMapRef<FCysfBufferProbeCS> Shader(GetGlobalShaderMap(GMaxRHIFeatureLevel));
            ResidentHash=Shader.GetResource()->GetShaderHash(Shader->GetResourceIndex()).ToString();ExecutedHash=Shader.GetComputeShader()->GetHash().ToString();
            FComputeShaderUtils::AddPass(Graph,RDG_EVENT_NAME("CyShaderForge buffer correctness"),Shader,Parameters,FIntVector(FMath::Max(1u,FMath::DivideAndRoundUp(Count,64u)),1,1));
            AddEnqueueCopyPass(Graph,&Readback,Output,Elements*4);Graph.Execute();Cmd.SubmitCommandsAndFlushGPU();Cmd.BlockUntilGPUIdle();
            Actual.SetNumUninitialized(Elements);const void* Bytes=Readback.Lock(Elements*4);FMemory::Memcpy(Actual.GetData(),Bytes,Elements*4);Readback.Unlock();
        });
        FlushRenderingCommands();bool Ok=Actual.Num()==int32(Elements);
        for (uint32 I=0;I<Elements && Ok;++I)Ok=Actual[I]==(I<Count ? ((Case.Input[I]*Case.Multiplier+Case.Addend)^Case.XorMask) : 0xcdcdcdcdu);
        const FString Name=TEXT("buffer-")+Case.Id+TEXT(".bin");IFileManager::Get().MakeDirectory(*Destination,true);
        Ok &= FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()),Actual.Num()*4),*(Destination/Name));
        auto Row=MakeShared<FJsonObject>();Row->SetStringField(TEXT("id"),Case.Id);Row->SetNumberField(TEXT("count"),Count);Row->SetNumberField(TEXT("guard_elements"),64);
        Row->SetNumberField(TEXT("dispatch_groups_x"),FMath::Max(1u,FMath::DivideAndRoundUp(Count,64u)));Row->SetStringField(TEXT("file"),Name);Row->SetBoolField(TEXT("passed"),Ok);
        Cases.Add(MakeShared<FJsonValueObject>(Row));Passed &= Ok;
    }
    auto Result=MakeShared<FJsonObject>();Result->SetNumberField(TEXT("schemaVersion"),1);Result->SetStringField(TEXT("workload_id"),TEXT("unreal_buffer_compute_v1"));
    Result->SetStringField(TEXT("shader_type"),TEXT("FCysfBufferProbeCS"));Result->SetBoolField(TEXT("passed"),Passed);Result->SetBoolField(TEXT("real_rhi"),Real);
    Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());Result->SetStringField(TEXT("backend"),Real ? GDynamicRHI->GetName() : TEXT("none"));
    Result->SetStringField(TEXT("output_hash"),ExecutedHash);Result->SetStringField(TEXT("resident_output_hash"),ResidentHash);
    Result->SetStringField(TEXT("gpu"),GRHIAdapterName);Result->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion);
    Result->SetNumberField(TEXT("vendor_id"),GRHIVendorId);Result->SetNumberField(TEXT("device_id"),GRHIDeviceId);
    Result->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion);Result->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate);
    Result->SetObjectField(TEXT("compute_plan"),Plan);Result->SetStringField(TEXT("compute_plan_sha256"),PlanHash);Result->SetArrayField(TEXT("cases"),Cases);
    Result->SetObjectField(TEXT("runtime_override"),CysfRuntimeOverrideReport());Result->SetBoolField(TEXT("requires_cooked_data"),FPlatformProperties::RequiresCookedData());Result->SetBoolField(TEXT("benchmarked"),false);
    FString OutputText;FJsonSerializer::Serialize(Result,TJsonWriterFactory<>::Create(&OutputText));IFileManager::Get().MakeDirectory(*Destination,true);
    const bool Saved=FFileHelper::SaveStringToFile(OutputText,*(Destination/TEXT("buffer-readbacks.json.pending")),FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) &&
        IFileManager::Get().Move(*(Destination/TEXT("buffer-readbacks.json")),*(Destination/TEXT("buffer-readbacks.json.pending")),false,true);
    FPlatformMisc::RequestExitWithStatus(false,Passed && Saved ? 0 : 1);return true;
}
