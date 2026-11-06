#include "CysfTextureCompute.h"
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

class FCysfTextureProbeCS : public FGlobalShader
{
    DECLARE_GLOBAL_SHADER(FCysfTextureProbeCS);
    SHADER_USE_PARAMETER_STRUCT(FCysfTextureProbeCS,FGlobalShader);
    BEGIN_SHADER_PARAMETER_STRUCT(FParameters,)
        SHADER_PARAMETER(uint32,Width)
        SHADER_PARAMETER(uint32,Height)
        SHADER_PARAMETER(uint32,MipLevel)
        SHADER_PARAMETER(uint32,Multiplier)
        SHADER_PARAMETER(uint32,Addend)
        SHADER_PARAMETER(uint32,XorMask)
        SHADER_PARAMETER_RDG_TEXTURE(Texture2D<uint>,InputTexture)
        SHADER_PARAMETER_RDG_BUFFER_UAV(RWStructuredBuffer<uint>,Output)
    END_SHADER_PARAMETER_STRUCT()
};
IMPLEMENT_GLOBAL_SHADER(FCysfTextureProbeCS,"/Plugin/CyShaderForgeHarness/Private/TextureProbe.usf","MainCS",SF_Compute);

namespace
{
uint32 TextureU32(const TSharedPtr<FJsonValue>& Value)
{
    checkf(Value.IsValid() && Value->Type==EJson::Number,TEXT("Expected a uint32 number"));
    const double Number=Value->AsNumber();
    checkf(FMath::IsFinite(Number) && Number>=0. && Number<=4294967295. && Number==double(uint32(Number)),TEXT("Invalid texture uint32"));
    return uint32(Number);
}
void TextureKeys(const TSharedPtr<FJsonObject>& Object,std::initializer_list<const TCHAR*> Names)
{
    checkf(Object.IsValid() && Object->Values.Num()==int32(Names.size()),TEXT("Unexpected texture plan fields"));
    for (const TCHAR* Name:Names)checkf(Object->HasField(Name),TEXT("Missing texture plan field"));
}
}

bool CysfRunTextureCompute()
{
    FString Destination;
    if (!FParse::Value(FCommandLine::Get(),TEXT("CysfTextureReport="),Destination))return false;
    Destination=FPaths::ConvertRelativePathToFull(Destination);FPaths::NormalizeFilename(Destination);
    FString File;checkf(FParse::Value(FCommandLine::Get(),TEXT("CysfComputePlan="),File),TEXT("Texture compute requires a declared plan"));
    File=FPaths::ConvertRelativePathToFull(File);FPaths::NormalizeFilename(File);
    checkf(File==Destination/TEXT("compute-plan.json"),TEXT("Texture plan must belong to this qualification trial"));
    TArray<uint8> PlanBytes;FString Text;TSharedPtr<FJsonObject> Plan;
    const int64 Size=IFileManager::Get().FileSize(*File);
    checkf(Size>0 && Size<=4*1024*1024 && FFileHelper::LoadFileToArray(PlanBytes,*File) && FFileHelper::LoadFileToString(Text,*File),TEXT("Missing or oversized texture plan"));
    uint8 Hash[SHA256_DIGEST_LENGTH];SHA256(PlanBytes.GetData(),PlanBytes.Num(),Hash);
    const FString PlanHash=BytesToHex(Hash,SHA256_DIGEST_LENGTH).ToLower();
    checkf(FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text),Plan) && Plan.IsValid(),TEXT("Invalid texture plan"));
    TextureKeys(Plan,{TEXT("schemaVersion"),TEXT("kind"),TEXT("format"),TEXT("cases")});
    checkf(TextureU32(Plan->TryGetField(TEXT("schemaVersion")))==1 && Plan->GetStringField(TEXT("kind"))==TEXT("CyShaderForge.UnrealTextureComputePlan") &&
        Plan->GetStringField(TEXT("format"))==TEXT("r32_uint"),TEXT("Unknown texture plan or format"));
    const auto& Requested=Plan->GetArrayField(TEXT("cases"));checkf(Requested.Num()>0 && Requested.Num()<=16,TEXT("Expected 1 through 16 texture cases"));
    struct FCase {FString Id;uint32 Width,Height,Mip,Multiplier,Addend,XorMask;TArray<TArray<uint32>> Mips;};
    TArray<FCase> Inputs;TSet<FString> Names;int64 Total=0;
    for (const auto& Value:Requested)
    {
        const auto Row=Value->AsObject();TextureKeys(Row,{TEXT("id"),TEXT("width"),TEXT("height"),TEXT("mips"),TEXT("mip_level"),TEXT("multiplier"),TEXT("addend"),TEXT("xor_mask")});FCase Case;
        Case.Id=Row->GetStringField(TEXT("id"));checkf(Case.Id.Len()>0 && Case.Id.Len()<=64 && !Names.Contains(Case.Id.ToLower()),TEXT("Invalid texture case id"));
        for (TCHAR C:Case.Id)checkf((C>='A' && C<='Z') || (C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-',TEXT("Invalid texture case id character"));
        Names.Add(Case.Id.ToLower());Case.Width=TextureU32(Row->TryGetField(TEXT("width")));Case.Height=TextureU32(Row->TryGetField(TEXT("height")));
        checkf(Case.Width>0 && Case.Width<=256 && Case.Height>0 && Case.Height<=256,TEXT("Texture extent exceeds 1 through 256"));
        const auto& Mips=Row->GetArrayField(TEXT("mips"));uint32 W=Case.Width,H=Case.Height,ExpectedMips=1;
        while (W>1 || H>1){W=FMath::Max(1u,W/2);H=FMath::Max(1u,H/2);++ExpectedMips;}
        checkf(Mips.Num()==int32(ExpectedMips),TEXT("Expected a complete texture mip chain"));W=Case.Width;H=Case.Height;
        for (const auto& Mip:Mips)
        {
            const auto& Values=Mip->AsArray();checkf(Values.Num()==int32(W*H),TEXT("Texture mip size differs from its extent"));
            Total+=Values.Num();checkf(Total<=262144,TEXT("Texture plan texel budget exceeded"));TArray<uint32> Texels;
            for (const auto& Input:Values)Texels.Add(TextureU32(Input));Case.Mips.Add(MoveTemp(Texels));W=FMath::Max(1u,W/2);H=FMath::Max(1u,H/2);
        }
        Case.Mip=TextureU32(Row->TryGetField(TEXT("mip_level")));checkf(Case.Mip<ExpectedMips,TEXT("Requested texture mip is absent"));
        Case.Multiplier=TextureU32(Row->TryGetField(TEXT("multiplier")));Case.Addend=TextureU32(Row->TryGetField(TEXT("addend")));Case.XorMask=TextureU32(Row->TryGetField(TEXT("xor_mask")));Inputs.Add(MoveTemp(Case));
    }
    const bool Real=GDynamicRHI && !GUsingNullRHI;bool Passed=Real;TArray<TSharedPtr<FJsonValue>> Cases;FString ResidentHash,ExecutedHash;
    if (Real)for (const FCase& Case:Inputs)
    {
        const uint32 Width=FMath::Max(1u,Case.Width>>Case.Mip),Height=FMath::Max(1u,Case.Height>>Case.Mip),Count=Width*Height,Elements=Count+64;TArray<uint32> Actual;
        ENQUEUE_RENDER_COMMAND(CysfTextureReadback)([&Actual,&ResidentHash,&ExecutedHash,&Case,Width,Height,Elements](FRHICommandListImmediate& Cmd)
        {
            const auto Desc=FRHITextureCreateDesc::Create2D(TEXT("CysfTextureInput"),Case.Width,Case.Height,PF_R32_UINT)
                .SetNumMips(Case.Mips.Num()).SetFlags(TexCreate_ShaderResource).SetInitialState(ERHIAccess::SRVMask);
            const FTextureRHIRef Texture=RHICreateTexture(Desc);uint32 W=Case.Width,H=Case.Height;
            for (int32 Mip=0;Mip<Case.Mips.Num();++Mip)
            {
                uint32 Pitch=0;uint8* Bytes=static_cast<uint8*>(RHILockTexture2D(Texture,Mip,RLM_WriteOnly,Pitch,false));
                checkf(Bytes && Pitch>=W*4,TEXT("Texture upload row pitch is invalid"));
                for (uint32 Y=0;Y<H;++Y)FMemory::Memcpy(Bytes+Y*Pitch,Case.Mips[Mip].GetData()+Y*W,W*4);
                RHIUnlockTexture2D(Texture,Mip,false);W=FMath::Max(1u,W/2);H=FMath::Max(1u,H/2);
            }
            FRHIGPUBufferReadback Readback(TEXT("CysfTextureCompute"));FRDGBuilder Graph(Cmd);
            const auto Input=Graph.RegisterExternalTexture(CreateRenderTarget(Texture,TEXT("CysfTextureInput")));
            const auto Output=Graph.CreateBuffer(FRDGBufferDesc::CreateStructuredDesc(4,Elements),TEXT("CysfTextureOutput"));
            auto* Parameters=Graph.AllocParameters<FCysfTextureProbeCS::FParameters>();
            Parameters->Width=Width;Parameters->Height=Height;Parameters->MipLevel=Case.Mip;Parameters->Multiplier=Case.Multiplier;Parameters->Addend=Case.Addend;Parameters->XorMask=Case.XorMask;
            Parameters->InputTexture=Input;Parameters->Output=Graph.CreateUAV(Output);AddClearUAVPass(Graph,Parameters->Output,0xcdcdcdcdu);
            const TShaderMapRef<FCysfTextureProbeCS> Shader(GetGlobalShaderMap(GMaxRHIFeatureLevel));
            ResidentHash=Shader.GetResource()->GetShaderHash(Shader->GetResourceIndex()).ToString();ExecutedHash=Shader.GetComputeShader()->GetHash().ToString();
            FComputeShaderUtils::AddPass(Graph,RDG_EVENT_NAME("CyShaderForge texture correctness"),Shader,Parameters,FIntVector(FMath::DivideAndRoundUp(Width,8u),FMath::DivideAndRoundUp(Height,8u),1));
            AddEnqueueCopyPass(Graph,&Readback,Output,Elements*4);Graph.Execute();Cmd.SubmitCommandsAndFlushGPU();Cmd.BlockUntilGPUIdle();
            Actual.SetNumUninitialized(Elements);const void* Bytes=Readback.Lock(Elements*4);FMemory::Memcpy(Actual.GetData(),Bytes,Elements*4);Readback.Unlock();
        });
        FlushRenderingCommands();bool Ok=Actual.Num()==int32(Elements);
        for (uint32 I=0;I<Elements && Ok;++I)Ok=Actual[I]==(I<Count ? ((Case.Mips[Case.Mip][I]*Case.Multiplier+Case.Addend)^Case.XorMask) : 0xcdcdcdcdu);
        const FString Name=TEXT("texture-")+Case.Id+TEXT(".bin");IFileManager::Get().MakeDirectory(*Destination,true);
        Ok &= FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()),Actual.Num()*4),*(Destination/Name));
        auto Row=MakeShared<FJsonObject>();Row->SetStringField(TEXT("id"),Case.Id);Row->SetNumberField(TEXT("count"),Count);Row->SetNumberField(TEXT("guard_elements"),64);
        Row->SetNumberField(TEXT("width"),Width);Row->SetNumberField(TEXT("height"),Height);Row->SetNumberField(TEXT("mip_level"),Case.Mip);
        Row->SetNumberField(TEXT("dispatch_groups_x"),FMath::DivideAndRoundUp(Width,8u));Row->SetNumberField(TEXT("dispatch_groups_y"),FMath::DivideAndRoundUp(Height,8u));
        Row->SetStringField(TEXT("file"),Name);Row->SetBoolField(TEXT("passed"),Ok);Cases.Add(MakeShared<FJsonValueObject>(Row));Passed &= Ok;
    }
    auto Result=MakeShared<FJsonObject>();Result->SetNumberField(TEXT("schemaVersion"),1);Result->SetStringField(TEXT("workload_id"),TEXT("unreal_texture_compute_v1"));
    Result->SetStringField(TEXT("shader_type"),TEXT("FCysfTextureProbeCS"));Result->SetBoolField(TEXT("passed"),Passed);Result->SetBoolField(TEXT("real_rhi"),Real);
    Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());Result->SetStringField(TEXT("backend"),Real ? GDynamicRHI->GetName() : TEXT("none"));
    Result->SetStringField(TEXT("output_hash"),ExecutedHash);Result->SetStringField(TEXT("resident_output_hash"),ResidentHash);
    Result->SetStringField(TEXT("gpu"),GRHIAdapterName);Result->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion);
    Result->SetNumberField(TEXT("vendor_id"),GRHIVendorId);Result->SetNumberField(TEXT("device_id"),GRHIDeviceId);
    Result->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion);Result->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate);
    Result->SetStringField(TEXT("format"),TEXT("r32_uint"));Result->SetObjectField(TEXT("compute_plan"),Plan);Result->SetStringField(TEXT("compute_plan_sha256"),PlanHash);Result->SetArrayField(TEXT("cases"),Cases);
    Result->SetObjectField(TEXT("runtime_override"),CysfRuntimeOverrideReport());Result->SetBoolField(TEXT("requires_cooked_data"),FPlatformProperties::RequiresCookedData());Result->SetBoolField(TEXT("benchmarked"),false);
    FString OutputText;FJsonSerializer::Serialize(Result,TJsonWriterFactory<>::Create(&OutputText));IFileManager::Get().MakeDirectory(*Destination,true);
    const bool Saved=FFileHelper::SaveStringToFile(OutputText,*(Destination/TEXT("texture-readbacks.json.pending")),FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) &&
        IFileManager::Get().Move(*(Destination/TEXT("texture-readbacks.json")),*(Destination/TEXT("texture-readbacks.json.pending")),false,true);
    FPlatformMisc::RequestExitWithStatus(false,Passed && Saved ? 0 : 1);return true;
}
