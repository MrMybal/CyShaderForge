#include "CysfQuestPlan.h"
#include "HAL/FileManager.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Misc/SecureHash.h"
#include "Serialization/JsonSerializer.h"
#include "openssl/sha.h"

FCysfQuestPlan CysfReadQuestPlan(const FString& Destination)
{
    FCysfQuestPlan Plan;FString File;
    if (!FParse::Value(FCommandLine::Get(),TEXT("CysfQuestScenePlan="),File))
    {
        for (int32 I=0;I<3;++I)
        {
            FCysfQuestCamera Camera;Camera.Id=FString::Printf(TEXT("view-%d"),I);
            Camera.Location=FVector(180,I==2 ? 70 : 0,I==1 ? 50 : 0);Camera.Rotation=(-Camera.Location).Rotation();
            Plan.Cases.Add(Camera);
        }
        return Plan;
    }
    File=FPaths::ConvertRelativePathToFull(File);FPaths::NormalizeFilename(File);
    FString Expected=Destination/TEXT("scene-plan.json");FPaths::NormalizeFilename(Expected);
    checkf(File==Expected,TEXT("Scene plan must belong to this unique qualification trial"));
    const int64 Size=IFileManager::Get().FileSize(*File);TArray<uint8> Bytes;FString Text;
    checkf(Size>0 && Size<=64*1024 && FFileHelper::LoadFileToArray(Bytes,*File) && FFileHelper::LoadFileToString(Text,*File),TEXT("Missing or oversized scene plan"));
    uint8 Hash[SHA256_DIGEST_LENGTH];SHA256(Bytes.GetData(),Bytes.Num(),Hash);Plan.SHA256=BytesToHex(Hash,SHA256_DIGEST_LENGTH).ToLower();
    checkf(FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text),Plan.Json) && Plan.Json.IsValid(),TEXT("Invalid scene plan JSON"));
    checkf(Plan.Json->GetIntegerField(TEXT("schemaVersion"))==1 && Plan.Json->GetStringField(TEXT("kind"))==TEXT("CyShaderForge.AndroidScenePlan"),TEXT("Unknown scene plan version"));
    if (Plan.Json->HasField(TEXT("rendering")))
    {
        auto Rendering=Plan.Json->GetObjectField(TEXT("rendering"));Plan.HasRendering=true;
        Plan.MobileHDR=Rendering->GetBoolField(TEXT("mobile_hdr"));Plan.PostProcessing=Rendering->GetBoolField(TEXT("post_processing"));Plan.ToneMapper=Rendering->GetBoolField(TEXT("tone_mapper"));
        if (Rendering->HasField(TEXT("backbuffer_dither_bits")))
        {
            const double Bits=Rendering->GetNumberField(TEXT("backbuffer_dither_bits"));
            checkf(FMath::IsFinite(Bits) && Bits>=0 && Bits<=32 && Bits==int32(Bits),TEXT("Invalid backbuffer dither override"));
            Plan.BackbufferDitherBits=int32(Bits);
        }
    }
    const auto& Cases=Plan.Json->GetArrayField(TEXT("cases"));checkf(Cases.Num()>0 && Cases.Num()<=16,TEXT("Expected 1 through 16 cameras"));
    TSet<FString> Names;int64 Pixels=0;
    for (const auto& Value:Cases)
    {
        auto Row=Value->AsObject();checkf(Row.IsValid(),TEXT("Invalid scene case"));FCysfQuestCamera Camera;
        Camera.Id=Row->GetStringField(TEXT("id"));
        checkf(Camera.Id.Len()>0 && Camera.Id.Len()<=64 && !Names.Contains(Camera.Id.ToLower()),TEXT("Invalid or duplicate camera id"));
        for (TCHAR C:Camera.Id)checkf((C>='A' && C<='Z') || (C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-',TEXT("Invalid camera id character"));
        Names.Add(Camera.Id.ToLower());
        const double W=Row->GetNumberField(TEXT("width")),H=Row->GetNumberField(TEXT("height"));
        checkf(FMath::IsFinite(W) && FMath::IsFinite(H) && W>=8 && H>=8 && W<=1024 && H<=1024 && W==int32(W) && H==int32(H),TEXT("Invalid camera extent"));
        Camera.Width=int32(W);Camera.Height=int32(H);Pixels+=int64(Camera.Width)*Camera.Height;
        checkf(Pixels<=1024*1024,TEXT("Scene plan exceeds one million pixels per phase"));
        auto Vector=[&](const TCHAR* Key,double Limit)
        {
            const auto& A=Row->GetArrayField(Key);checkf(A.Num()==3,TEXT("Expected three vector components"));double V[3];
            for (int32 I=0;I<3;++I){V[I]=A[I]->AsNumber();checkf(FMath::IsFinite(V[I]) && FMath::Abs(V[I])<=Limit,TEXT("Invalid camera vector"));}
            return FVector(V[0],V[1],V[2]);
        };
        Camera.Location=Vector(TEXT("location"),10000000.);const FVector Rotation=Vector(TEXT("rotation"),360.);
        Camera.Rotation=FRotator(Rotation.X,Rotation.Y,Rotation.Z);const double Fov=Row->GetNumberField(TEXT("fov"));
        checkf(FMath::IsFinite(Fov) && Fov>=5 && Fov<=150,TEXT("Invalid camera field of view"));Camera.Fov=float(Fov);
        if (Row->HasField(TEXT("temporal_frame_index")))
        {
            const double Index=Row->GetNumberField(TEXT("temporal_frame_index"));
            checkf(FMath::IsFinite(Index) && Index>=0 && Index<=65535 && Index==int32(Index),TEXT("Invalid temporal frame index"));
            Camera.TemporalFrameIndex=int32(Index);
        }
        Plan.Cases.Add(Camera);
    }
    return Plan;
}
