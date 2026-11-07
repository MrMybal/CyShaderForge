#include "CyShaderForgeBridge.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/CommandLine.h"
#include "Misc/EngineVersion.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Misc/ScopeLock.h"
#include "Modules/ModuleManager.h"
#include "ShaderCompilerJobTypes.h"
#include "ShaderPreprocessTypes.h"

// The stock engine supports explicit exports and debug-dump compilation. Automatic compile/cook
// interception is connected by the optional, version-checked RenderCore extension.
#if __has_include("CyShaderForgeHooks.h")
#include "CyShaderForgeHooks.h"
#define CYSF_ENGINE_HOOKS 1
#else
#define CYSF_ENGINE_HOOKS 0
#endif

namespace CyShaderForge
{
    bool HasEngineHooks() { return CYSF_ENGINE_HOOKS != 0; }
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    FString HashFile(const FString&);
    FString HashText(const FString&);
    FString ContextIdentity(FShaderCompileJob&);
    bool WriteJson(const FString&,const TSharedRef<FJsonObject>&);
    static FDelegateHandle PreprocessedHandle, KeyHandle;
    static FCriticalSection CaptureMutex;
    struct FOverride { FString Context, Original, Candidate, Engine, State; };
    static TArray<FOverride> Overrides;
    static FString ManifestHash, CaptureRoot, Filter, CaptureFormat, AuditRoot, AuditKey;
    static bool CookInvocation()
    {
        FString Run; FParse::Value(FCommandLine::Get(),TEXT("run="),Run);
        return IsRunningCookCommandlet() || Run.Equals(TEXT("Cook"),ESearchCase::IgnoreCase) || Run.Equals(TEXT("CookCommandlet"),ESearchCase::IgnoreCase) ||
            Run.Equals(TEXT("CookGlobalShaders"),ESearchCase::IgnoreCase) || Run.Equals(TEXT("CookGlobalShadersCommandlet"),ESearchCase::IgnoreCase);
    }

    void InstallHooks()
    {
        FString Folder = FPaths::ConvertRelativePathToFull(FPaths::ProjectConfigDir() / TEXT("CyShaderForge"));
        FPaths::NormalizeFilename(Folder);
        const FString ManifestPath = Folder / TEXT("overrides.json");
        if (IFileManager::Get().FileExists(*ManifestPath))
        {
            auto Manifest = ReadJson(ManifestPath);
            checkf(Manifest.IsValid() && Manifest->GetIntegerField(TEXT("schemaVersion")) == 1, TEXT("Invalid CyShaderForge override manifest"));
            ManifestHash = HashFile(ManifestPath);
            for (const auto& Value : Manifest->GetArrayField(TEXT("overrides")))
            {
                const auto Row = Value->AsObject(); const FString Relative = Row->GetStringField(TEXT("source"));
                FString Path = FPaths::ConvertRelativePathToFull(Folder / Relative); FPaths::NormalizeFilename(Path);
                checkf(!Relative.Contains(TEXT("..")) && !FPaths::IsRelative(Path) && Path.StartsWith(Folder + TEXT("/")), TEXT("Override source escapes its config directory"));
                FOverride Override; Override.Context = Row->GetStringField(TEXT("context_id"));
                Override.Original = Row->GetStringField(TEXT("original_sha256")); Override.Engine = Row->GetStringField(TEXT("engine_version"));
                Override.State = Row->GetStringField(TEXT("state"));
                if (Override.State==TEXT("host_validated"))
                {
                    checkf(Row->HasTypedField<EJson::Object>(TEXT("compiler_context")),TEXT("Recapture this override with an exact compiler build identity"));
                    const auto Build=Row->GetObjectField(TEXT("compiler_context"));
                    checkf(Build->GetStringField(TEXT("engine_build_sha256"))==HashFile(FPaths::EngineDir()/TEXT("Build/Build.version")) &&
                        Build->GetStringField(TEXT("rendercore_sha256"))==HashFile(FModuleManager::Get().GetModuleFilename(TEXT("RenderCore"))),TEXT("Override compiler build changed; recapture and revalidate before cooking"));
                }
                checkf(HashFile(Path) == Row->GetStringField(TEXT("candidate_sha256")), TEXT("CyShaderForge override source hash mismatch"));
                checkf(FFileHelper::LoadFileToString(Override.Candidate, *Path), TEXT("Cannot read CyShaderForge override"));
                checkf(Override.State == TEXT("host_validated") || (Override.State == TEXT("validation_only") && FParse::Param(FCommandLine::Get(), TEXT("CysfValidation")) && !CookInvocation()), TEXT("Unvalidated overrides require -CysfValidation and cannot be cooked"));
                if (Override.State==TEXT("host_validated"))
                {
                    const auto Validation=Row->GetObjectField(TEXT("validation"));
                    const FString RelativeRoot=Validation->GetStringField(TEXT("root"));
                    FString Root=FPaths::ConvertRelativePathToFull(Folder/RelativeRoot); FPaths::NormalizeFilename(Root);
                    checkf(!RelativeRoot.Contains(TEXT("..")) && Root.StartsWith(Folder+TEXT("/")),TEXT("Override evidence escapes project config"));
                    checkf(HashFile(Root/TEXT("checksums.json"))==Validation->GetStringField(TEXT("checksums_sha256")),TEXT("Override scene evidence index changed"));
                    const auto Checks=ReadJson(Root/TEXT("checksums.json")); checkf(Checks.IsValid(),TEXT("Missing override scene evidence index"));
                    for (const auto& Pair:Checks->Values)
                    {
                        FString File=FPaths::ConvertRelativePathToFull(Root/FString(*Pair.Key)); FPaths::NormalizeFilename(File);
                        checkf(!FString(*Pair.Key).Contains(TEXT("..")) && File.StartsWith(Root+TEXT("/")) && HashFile(File)==Pair.Value->AsString(),TEXT("Override scene evidence changed"));
                    }
                    const bool bControlled=Validation->GetStringField(TEXT("workload_id"))==TEXT("controlled_global_v1") || Validation->GetStringField(TEXT("workload_id"))==TEXT("controlled_runtime_global_v1");
                    const auto Assessment=ReadJson(Root/TEXT("assessment.json")),Request=ReadJson(Root/TEXT("request.json"));
                    const auto Receipt=ReadJson(Root/(bControlled ? TEXT("candidate/validation.json") : TEXT("scene-readbacks.json")));
                    checkf(Assessment && Request && Receipt && Assessment->GetBoolField(TEXT("passed")),TEXT("Cook override requires passing retained evidence"));
                    checkf(bControlled ? Assessment->GetBoolField(TEXT("independent_cpu_oracle")) : (Assessment->GetBoolField(TEXT("stable")) && Assessment->GetBoolField(TEXT("shader_exercised"))),TEXT("Cook override lacks exercised scene evidence or independent controlled CPU oracle"));
                    checkf(Request->GetStringField(TEXT("context_id"))==Override.Context && Request->GetObjectField(TEXT("candidate"))->GetStringField(TEXT("source_sha256"))==Row->GetStringField(TEXT("candidate_sha256")) &&
                        Request->GetObjectField(TEXT("baseline"))->GetStringField(TEXT("source_sha256"))==Override.Original && Receipt->GetStringField(TEXT("engine_version"))==Override.Engine &&
                        (bControlled ? Receipt->GetStringField(TEXT("context_id"))==Override.Context && Receipt->GetStringField(TEXT("candidate_sha256"))==Row->GetStringField(TEXT("candidate_sha256")) : Receipt->GetStringField(TEXT("request_sha256"))==HashFile(Root/TEXT("request.json"))),TEXT("Cook override differs from validated shader/context/build"));
                }
                Overrides.Add(MoveTemp(Override));
            }
        }
        FParse::Value(FCommandLine::Get(), TEXT("CysfCaptureDir="), CaptureRoot);
        FParse::Value(FCommandLine::Get(), TEXT("CysfShaderFilter="), Filter);
        FParse::Value(FCommandLine::Get(), TEXT("CysfShaderFormat="), CaptureFormat);
        FParse::Value(FCommandLine::Get(), TEXT("CysfAuditDir="), AuditRoot);
#if CYSF_ENGINE_HOOKS
        if (!AuditRoot.IsEmpty())
        {
            AuditRoot=FPaths::ConvertRelativePathToFull(AuditRoot);
            checkf(!IFileManager::Get().DirectoryExists(*AuditRoot),TEXT("Choose a new compiler audit directory"));
            IFileManager::Get().MakeDirectory(*AuditRoot,true);
            auto Session=MakeShared<FJsonObject>(); Session->SetNumberField(TEXT("schemaVersion"),1);
            Session->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());
            Session->SetBoolField(TEXT("cook"),CookInvocation()); Session->SetBoolField(TEXT("engine_hooks_compiled"),true);
            Session->SetStringField(TEXT("override_manifest_sha256"),ManifestHash);
            Session->SetStringField(TEXT("plugin_sha256"),HashFile(FModuleManager::Get().GetModuleFilename(TEXT("CyShaderForge"))));
            Session->SetBoolField(TEXT("fresh_shader_key"),FParse::Param(FCommandLine::Get(),TEXT("CysfFreshShaderKey")));
            checkf(WriteJson(AuditRoot/TEXT("session.json"),Session),TEXT("Could not write compiler audit session"));
            if (FParse::Param(FCommandLine::Get(),TEXT("CysfFreshShaderKey"))) AuditKey=HashText(AuditRoot);
        }
        KeyHandle = CysfEngine::ShaderMapKey().AddLambda([](FString& Key)
        {
            if (!ManifestHash.IsEmpty()) Key += TEXT("_CYSF_") + ManifestHash;
            if (!AuditKey.IsEmpty()) Key += TEXT("_CYSF_AUDIT_") + AuditKey;
        });
        PreprocessedHandle = CysfEngine::Preprocessed().AddLambda([](FShaderCompileJob& Job)
        {
            if (!Job.PreprocessOutput.GetSucceeded()) return;
            const FString Name = Job.Input.ShaderName + TEXT(" ") + Job.Input.DebugGroupName + TEXT(" ") + Job.Input.VirtualSourceFilePath;
            const bool bCapture = !CaptureRoot.IsEmpty() && !Filter.IsEmpty() && Name.Contains(Filter) &&
                (CaptureFormat.IsEmpty() || Job.Input.ShaderFormat.ToString() == CaptureFormat);
            if (!bCapture && Overrides.IsEmpty()) return;
            const FString Context = ContextIdentity(Job);
            if (bCapture)
            {
                FScopeLock Guard(&CaptureMutex); FString Error;
                const FString Destination = CaptureRoot / Context;
                if (!IFileManager::Get().DirectoryExists(*Destination) && !CaptureJob(Job, Destination, Error, true)) { UE_LOG(LogTemp, Warning, TEXT("CyShaderForge capture: %s"), *Error); }
            }
            for (const FOverride& Override : Overrides)
            {
                if (Override.Context != Context || Override.Engine != FEngineVersion::Current().ToString()) continue;
                const FString Original(Job.PreprocessOutput.GetSourceViewWide());
                checkf(HashText(Original) == Override.Original, TEXT("CyShaderForge override base differs from capture"));
                const auto Text = StringCast<FShaderSource::CharType>(*Override.Candidate, Override.Candidate.Len());
                Job.PreprocessOutput.EditSource().Set(FShaderSource::FViewType(Text.Get(), Text.Length()));
                Job.bInputHashSet=false;
                Job.Input.Hash=FShaderCompilerInputHash::Zero;
                if (!AuditRoot.IsEmpty())
                {
                    FScopeLock Guard(&CaptureMutex);
                    auto Event=MakeShared<FJsonObject>(); Event->SetNumberField(TEXT("schemaVersion"),1);
                    Event->SetStringField(TEXT("context_id"),Context); Event->SetStringField(TEXT("original_sha256"),Override.Original);
                    Event->SetStringField(TEXT("candidate_sha256"),HashText(Override.Candidate)); Event->SetStringField(TEXT("engine_version"),Override.Engine);
                    Event->SetStringField(TEXT("state"),Override.State); Event->SetBoolField(TEXT("cook"),CookInvocation());
                    Event->SetStringField(TEXT("shader_name"),Job.Input.ShaderName); Event->SetStringField(TEXT("debug_group"),Job.Input.DebugGroupName);
                    Event->SetStringField(TEXT("virtual_source"),Job.Input.VirtualSourceFilePath);
                    checkf(WriteJson(AuditRoot/(TEXT("applied-")+Context+TEXT(".json")),Event),TEXT("Could not retain compiler substitution audit"));
                }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge override applied: %s"), *Context);
                break;
            }
        });
#else
        checkf(Overrides.IsEmpty() && CaptureRoot.IsEmpty(),TEXT("Automatic captures/cook overrides require the compiled CyShaderForge RenderCore source extension; refusing an inactive override configuration"));
#endif
    }
    void RemoveHooks()
    {
#if CYSF_ENGINE_HOOKS
        CysfEngine::Preprocessed().Remove(PreprocessedHandle); CysfEngine::ShaderMapKey().Remove(KeyHandle);
#endif
        Overrides.Empty(); ManifestHash.Empty(); AuditRoot.Empty(); AuditKey.Empty(); CaptureRoot.Empty(); Filter.Empty(); CaptureFormat.Empty();
    }
}
