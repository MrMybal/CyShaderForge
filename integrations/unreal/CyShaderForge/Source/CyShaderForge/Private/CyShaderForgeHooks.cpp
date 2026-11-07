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
    struct FRejected { FString Context, Reason; };
    static TArray<FOverride> Overrides;
    static TArray<FRejected> Rejected;
    static TSet<FString> AppliedContexts;
    static FString ManifestHash, CaptureRoot, Filter, CaptureFormat, AuditRoot, AuditKey;
    static bool CookInvocation()
    {
        FString Run; FParse::Value(FCommandLine::Get(),TEXT("run="),Run);
        return IsRunningCookCommandlet() || Run.Equals(TEXT("Cook"),ESearchCase::IgnoreCase) || Run.Equals(TEXT("CookCommandlet"),ESearchCase::IgnoreCase) ||
            Run.Equals(TEXT("CookGlobalShaders"),ESearchCase::IgnoreCase) || Run.Equals(TEXT("CookGlobalShadersCommandlet"),ESearchCase::IgnoreCase);
    }

    // A rejected row is never applied. It is reported as an Error (which fails a
    // cook) instead of crashing the editor, so a stale override after an engine
    // rebuild or a Material edit leaves the original shader and a clear reason.
    static void Reject(const FString& Context, const FString& Reason)
    {
        UE_LOG(LogTemp, Error, TEXT("CyShaderForge override %s rejected: %s"), Context.IsEmpty() ? TEXT("<unknown>") : *Context, *Reason);
        Rejected.Add({Context, Reason});
    }

    static bool CheckEvidence(const TSharedPtr<FJsonObject>& Row, const FString& Folder, const FOverride& Override, FString& Error)
    {
        const TSharedPtr<FJsonObject>* ValidationPtr = nullptr;
        if (!Row->TryGetObjectField(TEXT("validation"), ValidationPtr) || !ValidationPtr->IsValid()) { Error = TEXT("missing validation evidence"); return false; }
        const TSharedPtr<FJsonObject>& Validation = *ValidationPtr;
        const FString RelativeRoot = Validation->GetStringField(TEXT("root"));
        FString Root = FPaths::ConvertRelativePathToFull(Folder / RelativeRoot); FPaths::NormalizeFilename(Root);
        if (RelativeRoot.Contains(TEXT("..")) || !Root.StartsWith(Folder + TEXT("/"))) { Error = TEXT("evidence escapes project config"); return false; }
        if (HashFile(Root / TEXT("checksums.json")) != Validation->GetStringField(TEXT("checksums_sha256"))) { Error = TEXT("scene evidence index changed"); return false; }
        const auto Checks = ReadJson(Root / TEXT("checksums.json"));
        if (!Checks.IsValid()) { Error = TEXT("missing scene evidence index"); return false; }
        for (const auto& Pair : Checks->Values)
        {
            FString File = FPaths::ConvertRelativePathToFull(Root / FString(*Pair.Key)); FPaths::NormalizeFilename(File);
            if (FString(*Pair.Key).Contains(TEXT("..")) || !File.StartsWith(Root + TEXT("/")) || HashFile(File) != Pair.Value->AsString()) { Error = TEXT("scene evidence changed: ") + Pair.Key; return false; }
        }
        const FString Workload = Validation->GetStringField(TEXT("workload_id"));
        const bool bControlled = Workload == TEXT("controlled_global_v1") || Workload == TEXT("controlled_runtime_global_v1");
        const auto Assessment = ReadJson(Root / TEXT("assessment.json")), Request = ReadJson(Root / TEXT("request.json"));
        const auto Receipt = ReadJson(Root / (bControlled ? TEXT("candidate/validation.json") : TEXT("scene-readbacks.json")));
        bool bPassed = false, bOracle = false, bStable = false, bExercised = false;
        if (!Assessment || !Request || !Receipt || !Assessment->TryGetBoolField(TEXT("passed"), bPassed) || !bPassed) { Error = TEXT("requires passing retained evidence"); return false; }
        Assessment->TryGetBoolField(TEXT("independent_cpu_oracle"), bOracle);
        Assessment->TryGetBoolField(TEXT("stable"), bStable); Assessment->TryGetBoolField(TEXT("shader_exercised"), bExercised);
        if (bControlled ? !bOracle : !(bStable && bExercised)) { Error = TEXT("lacks exercised scene evidence or independent controlled CPU oracle"); return false; }
        const TSharedPtr<FJsonObject>* Candidate = nullptr; const TSharedPtr<FJsonObject>* Baseline = nullptr;
        if (!Request->TryGetObjectField(TEXT("candidate"), Candidate) || !Request->TryGetObjectField(TEXT("baseline"), Baseline)) { Error = TEXT("incomplete validation request"); return false; }
        const bool bSame = Request->GetStringField(TEXT("context_id")) == Override.Context &&
            (*Candidate)->GetStringField(TEXT("source_sha256")) == Row->GetStringField(TEXT("candidate_sha256")) &&
            (*Baseline)->GetStringField(TEXT("source_sha256")) == Override.Original && Receipt->GetStringField(TEXT("engine_version")) == Override.Engine &&
            (bControlled ? Receipt->GetStringField(TEXT("context_id")) == Override.Context && Receipt->GetStringField(TEXT("candidate_sha256")) == Row->GetStringField(TEXT("candidate_sha256"))
                         : Receipt->GetStringField(TEXT("request_sha256")) == HashFile(Root / TEXT("request.json")));
        if (!bSame) { Error = TEXT("differs from the validated shader/context/build"); return false; }
        return true;
    }

    static bool LoadOverride(const TSharedPtr<FJsonObject>& Row, const FString& Folder, FOverride& Override, FString& Error)
    {
        FString Relative;
        if (!Row.IsValid() || !Row->TryGetStringField(TEXT("source"), Relative)) { Error = TEXT("malformed override row"); return false; }
        Row->TryGetStringField(TEXT("context_id"), Override.Context);
        FString Path = FPaths::ConvertRelativePathToFull(Folder / Relative); FPaths::NormalizeFilename(Path);
        if (Relative.Contains(TEXT("..")) || FPaths::IsRelative(Path) || !Path.StartsWith(Folder + TEXT("/"))) { Error = TEXT("override source escapes its config directory"); return false; }
        Override.Original = Row->GetStringField(TEXT("original_sha256")); Override.Engine = Row->GetStringField(TEXT("engine_version"));
        Override.State = Row->GetStringField(TEXT("state"));
        if (Override.Engine != FEngineVersion::Current().ToString()) { Error = TEXT("recorded for engine ") + Override.Engine + TEXT(", running ") + FEngineVersion::Current().ToString(); return false; }
        if (Override.State != TEXT("host_validated") && Override.State != TEXT("validation_only")) { Error = TEXT("unknown override state ") + Override.State; return false; }
        // Technical identity checks only: the right engine build, the right original job and an intact
        // candidate. Validation evidence is optional; when a row carries it, it must still match.
        // A rebuilt engine or RenderCore does not by itself change the generated shader: the
        // exact context identity and the original source hash are checked when the job is
        // compiled. Report the difference, keep the override.
        const TSharedPtr<FJsonObject>* Build = nullptr;
        if (Row->TryGetObjectField(TEXT("compiler_context"), Build) && Build->IsValid() &&
            ((*Build)->GetStringField(TEXT("engine_build_sha256")) != HashFile(FPaths::EngineDir() / TEXT("Build/Build.version")) ||
             (*Build)->GetStringField(TEXT("rendercore_sha256")) != HashFile(FModuleManager::Get().GetModuleFilename(TEXT("RenderCore")))))
            UE_LOG(LogTemp, Warning, TEXT("CyShaderForge override %s was captured with another engine/RenderCore build; it applies only if the compiled job is identical"), *Override.Context);
        if (HashFile(Path) != Row->GetStringField(TEXT("candidate_sha256"))) { Error = TEXT("override source hash mismatch"); return false; }
        if (!FFileHelper::LoadFileToString(Override.Candidate, *Path)) { Error = TEXT("cannot read override source"); return false; }
        const TSharedPtr<FJsonObject>* Validation = nullptr;
        const bool bEvidence = Row->TryGetObjectField(TEXT("validation"), Validation) && Validation->IsValid();
        if (Override.State == TEXT("host_validated") && !bEvidence) { Error = TEXT("host_validated override without its evidence"); return false; }
        return !bEvidence || CheckEvidence(Row, Folder, Override, Error);
    }

    void InstallHooks()
    {
        FString Folder = FPaths::ConvertRelativePathToFull(FPaths::ProjectConfigDir() / TEXT("CyShaderForge"));
        FPaths::NormalizeFilename(Folder);
        const FString ManifestPath = Folder / TEXT("overrides.json");
        if (IFileManager::Get().FileExists(*ManifestPath))
        {
            auto Manifest = ReadJson(ManifestPath);
            int32 Schema = 0; const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
            if (!Manifest.IsValid() || !Manifest->TryGetNumberField(TEXT("schemaVersion"), Schema) || Schema != 1 || !Manifest->TryGetArrayField(TEXT("overrides"), Rows))
                Reject(FString(), TEXT("invalid override manifest ") + ManifestPath);
            else
            {
                ManifestHash = HashFile(ManifestPath);
                for (const auto& Value : *Rows)
                {
                    FOverride Override; FString Error;
                    if (LoadOverride(Value->AsObject(), Folder, Override, Error)) Overrides.Add(MoveTemp(Override));
                    else Reject(Override.Context, Error);
                }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge overrides: %d loaded, %d rejected"), Overrides.Num(), Rejected.Num());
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
            TArray<TSharedPtr<FJsonValue>> Loaded, Refused;
            for (const FOverride& Override : Overrides) Loaded.Add(MakeShared<FJsonValueString>(Override.Context));
            for (const FRejected& Row : Rejected)
            {
                auto Item = MakeShared<FJsonObject>(); Item->SetStringField(TEXT("context_id"), Row.Context); Item->SetStringField(TEXT("reason"), Row.Reason);
                Refused.Add(MakeShared<FJsonValueObject>(Item));
            }
            Session->SetArrayField(TEXT("loaded_overrides"), Loaded); Session->SetArrayField(TEXT("rejected_overrides"), Refused);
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
                if (HashText(Original) != Override.Original)
                {
                    // Same context identity but different preprocessed text: never substitute.
                    UE_LOG(LogTemp, Error, TEXT("CyShaderForge override %s not applied: compiler input differs from the captured original"), *Context);
                    break;
                }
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
                { FScopeLock Guard(&CaptureMutex); AppliedContexts.Add(Context); }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge override applied: %s"), *Context);
                break;
            }
        });
#else
        if (!Overrides.IsEmpty() || !CaptureRoot.IsEmpty())
        {
            // Nothing can be substituted without the RenderCore extension: say so loudly, keep the editor usable.
            UE_LOG(LogTemp, Error, TEXT("CyShaderForge: %d override(s)/capture request ignored; automatic captures and cook overrides require the compiled RenderCore source extension"), Overrides.Num());
            Overrides.Empty(); CaptureRoot.Empty();
        }
#endif
    }
    void RemoveHooks()
    {
#if CYSF_ENGINE_HOOKS
        CysfEngine::Preprocessed().Remove(PreprocessedHandle); CysfEngine::ShaderMapKey().Remove(KeyHandle);
        if (!AuditRoot.IsEmpty())
        {
            // Overrides that no compile job reached: Material/engine edits change the
            // context identity, and cached shader maps never recompile.
            FScopeLock Guard(&CaptureMutex);
            auto Status = MakeShared<FJsonObject>(); Status->SetNumberField(TEXT("schemaVersion"), 1);
            TArray<TSharedPtr<FJsonValue>> Applied, Unapplied;
            for (const FOverride& Override : Overrides)
            {
                if (AppliedContexts.Contains(Override.Context)) Applied.Add(MakeShared<FJsonValueString>(Override.Context));
                else
                {
                    Unapplied.Add(MakeShared<FJsonValueString>(Override.Context));
                    UE_LOG(LogTemp, Warning, TEXT("CyShaderForge override %s was never applied in this session"), *Override.Context);
                }
            }
            Status->SetArrayField(TEXT("applied"), Applied); Status->SetArrayField(TEXT("unapplied"), Unapplied);
            Status->SetNumberField(TEXT("rejected"), Rejected.Num());
            WriteJson(AuditRoot / TEXT("overrides-status.json"), Status);
        }
#endif
        Overrides.Empty(); Rejected.Empty(); AppliedContexts.Empty(); ManifestHash.Empty(); AuditRoot.Empty(); AuditKey.Empty(); CaptureRoot.Empty(); Filter.Empty(); CaptureFormat.Empty();
    }
}
