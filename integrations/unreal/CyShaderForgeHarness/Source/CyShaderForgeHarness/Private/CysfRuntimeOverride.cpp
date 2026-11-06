#include "CysfRuntimeOverride.h"
#include "HAL/FileManager.h"
#include "HAL/ThreadSafeCounter.h"
#include "Misc/CommandLine.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Misc/ScopeLock.h"
#include "Misc/SecureHash.h"
#include "RHI.h"
#include "Runtime/Launch/Resources/Version.h"
#include "Serialization/JsonSerializer.h"
#include "openssl/sha.h"
#if __has_include("CysfRuntimeShaderHooks.h")
#include "CysfRuntimeShaderHooks.h"
#define CYSF_RUNTIME_HOOK 1
#else
#define CYSF_RUNTIME_HOOK 0
#endif

namespace CysfRuntimeOverrideState
{
    FDelegateHandle Handle;FCriticalSection Mutex;FThreadSafeCounter Applied;
    FString Original,Stage,OutputHash,ArtifactHash,Context,RequestHash;
    TArray<uint8> Code;TRefCountPtr<FRHIShader> Cached;
    bool Requested=false,Loaded=false;
    FString SHA(const TArray<uint8>& Bytes)
    {
        uint8 Value[SHA256_DIGEST_LENGTH];SHA256(Bytes.GetData(),Bytes.Num(),Value);
        return BytesToHex(Value,SHA256_DIGEST_LENGTH).ToLower();
    }
}

void CysfInstallRuntimeOverride()
{
    using namespace CysfRuntimeOverrideState;
    FString File;Requested=FParse::Value(FCommandLine::Get(),TEXT("CysfRuntimeShaderOverride="),File);
    if (!Requested) return;
#if CYSF_RUNTIME_HOOK && !UE_BUILD_SHIPPING
    FString Destination,BufferDestination,TextureDestination;
    const bool Scene=FParse::Value(FCommandLine::Get(),TEXT("CysfQuestSceneReport="),Destination);
    const bool Buffer=FParse::Value(FCommandLine::Get(),TEXT("CysfBufferReport="),BufferDestination);
    const bool Texture=FParse::Value(FCommandLine::Get(),TEXT("CysfTextureReport="),TextureDestination);
    checkf(int32(Scene)+int32(Buffer)+int32(Texture)==1,TEXT("Runtime shader overrides require exactly one opt-in qualification harness"));
    if (Buffer)Destination=BufferDestination;
    if (Texture)Destination=TextureDestination;
    File=FPaths::ConvertRelativePathToFull(File);Destination=FPaths::ConvertRelativePathToFull(Destination);
    FPaths::NormalizeFilename(File);FPaths::NormalizeFilename(Destination);
    checkf(File==Destination/TEXT("runtime-override.json"),TEXT("Override must belong to this unique qualification trial"));
    TArray<uint8> RequestBytes;checkf(FFileHelper::LoadFileToArray(RequestBytes,*File),TEXT("Missing runtime override request"));RequestHash=SHA(RequestBytes);
    FString Text;TSharedPtr<FJsonObject> Request;
    checkf(FFileHelper::LoadFileToString(Text,*File) && FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text),Request) && Request.IsValid(),TEXT("Invalid runtime override request"));
    checkf(Request->GetIntegerField(TEXT("schemaVersion"))==1 && Request->GetStringField(TEXT("engine_version"))==FEngineVersion::Current().ToString(),TEXT("Runtime override engine build differs"));
    Original=Request->GetStringField(TEXT("original_output_hash"));OutputHash=Request->GetStringField(TEXT("output_hash"));
    ArtifactHash=Request->GetStringField(TEXT("artifact_sha256"));Stage=Request->GetStringField(TEXT("stage"));Context=Request->GetStringField(TEXT("context_id"));
    checkf(!(Buffer || Texture) || Stage==TEXT("compute"),TEXT("Declared compute harness requires a compute shader"));
    checkf(Stage==TEXT("pixel") || Stage==TEXT("vertex") || Stage==TEXT("compute"),TEXT("Runtime override stage needs a registered RHI factory"));
    const FString Artifact=Destination/TEXT("candidate.uebin");const int64 Size=IFileManager::Get().FileSize(*Artifact);
    checkf(Size>0 && Size<=64*1024*1024 && FFileHelper::LoadFileToArray(Code,*Artifact) && SHA(Code)==ArtifactHash,TEXT("Runtime override artifact differs from the compiled candidate"));
    Loaded=true;
    Handle=CysfRuntime::CookedShader().AddLambda([](const FString& Hash,TRefCountPtr<FRHIShader>& Result)
    {
        if (!Hash.Equals(Original,ESearchCase::IgnoreCase)) return;
        FScopeLock Lock(&Mutex);
        if (!Cached)
        {
#if ENGINE_MAJOR_VERSION==5 && ENGINE_MINOR_VERSION>=8
            FShaderHash CandidateHash;
#else
            FSHAHash CandidateHash;
#endif
            CandidateHash.FromString(OutputHash);
            if (Stage==TEXT("pixel")) Cached=RHICreatePixelShader(Code,CandidateHash);
            else if (Stage==TEXT("vertex")) Cached=RHICreateVertexShader(Code,CandidateHash);
            else Cached=RHICreateComputeShader(Code,CandidateHash);
            checkf(Cached.IsValid(),TEXT("Runtime candidate RHI creation failed"));
            // Match the library's ordinary RHI identity stamping; Vulkan's
            // RHICreate* factories do not attach this hash themselves.
            Cached->SetHash(CandidateHash);
        }
        Result=Cached;Applied.Increment();
    });
#else
    checkf(false,TEXT("Runtime overrides require the optional compiled runtime hook and a non-Shipping qualification harness"));
#endif
}

void CysfRemoveRuntimeOverride()
{
    using namespace CysfRuntimeOverrideState;
#if CYSF_RUNTIME_HOOK
    CysfRuntime::CookedShader().Remove(Handle);
#endif
    FScopeLock Lock(&Mutex);Cached.SafeRelease();Code.Empty();
}

TSharedRef<FJsonObject> CysfRuntimeOverrideReport()
{
    using namespace CysfRuntimeOverrideState;
    auto R=MakeShared<FJsonObject>();R->SetBoolField(TEXT("hooks_compiled"),CYSF_RUNTIME_HOOK!=0);
    R->SetBoolField(TEXT("requested"),Requested);R->SetBoolField(TEXT("loaded"),Loaded);R->SetNumberField(TEXT("applied"),Applied.GetValue());
    R->SetStringField(TEXT("original_output_hash"),Original);R->SetStringField(TEXT("output_hash"),OutputHash);
    R->SetStringField(TEXT("artifact_sha256"),ArtifactHash);R->SetStringField(TEXT("context_id"),Context);
    R->SetStringField(TEXT("stage"),Stage);R->SetStringField(TEXT("request_sha256"),RequestHash);
    R->SetStringField(TEXT("scope"),TEXT("Development process-local cooked shader content hash; packaged files are unchanged"));return R;
}
