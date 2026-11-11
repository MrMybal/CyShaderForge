#include "CyShaderForgeBridge.h"
#include "CyShaderForgeContextIdentity.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformProcess.h"
#include "HAL/PlatformMisc.h"
#include "HAL/IConsoleManager.h"
#include "Misc/DateTime.h"
#include "Misc/FileHelper.h"
#include "Misc/CommandLine.h"
#include "Misc/EngineVersion.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Misc/ScopeLock.h"
#include "Modules/ModuleManager.h"
#include "ShaderCompilerJobTypes.h"
#include "ShaderPreprocessTypes.h"
#include "Runtime/Launch/Resources/Version.h"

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
    FString HashBytes(const TArray<uint8>&);
    FString HashFile(const FString&);
    FString HashText(const FString&);
    bool ContextIdentity(FShaderCompileJob&, FString&, FString&);
    FString SourceText(const FShaderPreprocessOutput&);
    bool WriteJson(const FString&,const TSharedRef<FJsonObject>&);
    static FDelegateHandle PreprocessedHandle, KeyHandle;
    static FCriticalSection CaptureMutex;
    struct FOverride { FString Context, Original, Candidate, Engine, State; };
    struct FRejected { FString Context, Reason; };
    static TArray<FOverride> Overrides;
    static TArray<FRejected> Rejected;
    static TSet<FString> AppliedContexts;
    static FString ManifestHash, CaptureRoot, Filter, CaptureFormat, AuditRoot, AuditKey;
    namespace Rules
    {
        const TCHAR* Version();
        bool IsKnown(const FString& Rule);
        bool Apply(const FString& Rule, const FString& ShaderType, FString& Source, FString& Reason);
        bool FindMaterialFunction(const FString& Source, int32& Start, int32& End);
        FString NormalizeMaterialFunction(const FString& Text);
    }
    // Platform rules, one file per shader format: Config/CyShaderForge/Rules/<ShaderFormat>.json.
    struct FRuleStats { int32 Applied = 0; TMap<FString, int32> Skipped; };
    static TMap<FString, TArray<FString>> PlatformRules;
    static TMap<FString, FRuleStats> RuleStats;
    static FString RulesHash;
    // Validated Material code replacements, one manifest per shader format:
    // Config/CyShaderForge/Materials/<ShaderFormat>.json -> {key: CalcPixelMaterialInputs text}.
    static TMap<FString, TMap<FString, FString>> MaterialCode;

    // Git on Windows (core.autocrlf) may write the project's text files with CRLF line endings, while their hashes
    // were taken from the LF bytes CyShaderForge wrote. A file matches when its bytes, or the same bytes with CRLF
    // turned into LF, have the expected hash; bOutLF says which one did. Other bytes are never changed, so a binary
    // file only matches as it is.
    static TArray<uint8> ToLF(const TArray<uint8>& Bytes)
    {
        TArray<uint8> Result;
        Result.Reserve(Bytes.Num());
        for (int32 Index = 0; Index < Bytes.Num(); ++Index)
        {
            if (Bytes[Index] != '\r' || Index + 1 >= Bytes.Num() || Bytes[Index + 1] != '\n') Result.Add(Bytes[Index]);
        }
        return Result;
    }
    static bool MatchesHash(const FString& File, const FString& Expected, bool* bOutLF = nullptr)
    {
        TArray<uint8> Bytes;
        if (Expected.IsEmpty() || !FFileHelper::LoadFileToArray(Bytes, *File)) return false;
        bool bLF = false;
        if (HashBytes(Bytes) != Expected)
        {
            const TArray<uint8> LF = ToLF(Bytes);
            if (LF.Num() == Bytes.Num() || HashBytes(LF) != Expected) return false;
            bLF = true;
        }
        if (bOutLF) *bOutLF = bLF;
        return true;
    }
    // The text of a file accepted by MatchesHash, in the form that was hashed and validated.
    static bool LoadText(const FString& File, bool bLF, FString& OutText)
    {
        if (!FFileHelper::LoadFileToString(OutText, *File)) return false;
        if (bLF) OutText.ReplaceInline(TEXT("\r\n"), TEXT("\n"), ESearchCase::CaseSensitive);
        return true;
    }
    // Hash of a text file in its LF form: the same whatever line endings git wrote.
    static FString HashTextFile(const FString& File)
    {
        TArray<uint8> Bytes;
        return FFileHelper::LoadFileToArray(Bytes, *File) ? HashBytes(ToLF(Bytes)) : FString();
    }

    static void LoadMaterialCode(const FString& Folder, FString& Key)
    {
        TArray<FString> Files;
        IFileManager::Get().FindFiles(Files, *(Folder / TEXT("Materials") / TEXT("*.json")), true, false);
        Files.Sort();
        for (const FString& Name : Files)
        {
            const FString Path = Folder / TEXT("Materials") / Name;
            const FString Format = FPaths::GetBaseFilename(Name);
            const auto Json = ReadJson(Path);
            int32 Schema = 0; const TArray<TSharedPtr<FJsonValue>>* Rows = nullptr;
            if (!Json.IsValid() || !Json->TryGetNumberField(TEXT("schemaVersion"), Schema) || Schema != 1 || !Json->TryGetArrayField(TEXT("replacements"), Rows))
            {
                UE_LOG(LogTemp, Error, TEXT("CyShaderForge Material code manifest %s is invalid and was ignored"), *Path);
                continue;
            }
            TMap<FString, FString> Set;
            for (const auto& Value : *Rows)
            {
                const TSharedPtr<FJsonObject> Row = Value.IsValid() ? Value->AsObject() : nullptr;
                FString RowKey, Relative, Sha, Text;
                if (!Row.IsValid() || !Row->TryGetStringField(TEXT("key"), RowKey) || !Row->TryGetStringField(TEXT("file"), Relative) || !Row->TryGetStringField(TEXT("sha256"), Sha))
                {
                    UE_LOG(LogTemp, Error, TEXT("CyShaderForge Material code row in %s is malformed and was ignored"), *Path);
                    continue;
                }
                FString File = FPaths::ConvertRelativePathToFull(Folder / TEXT("Materials") / Relative); FPaths::NormalizeFilename(File);
                bool bLF = false;
                if (Relative.Contains(TEXT("..")) || !File.StartsWith(Folder + TEXT("/")) || !MatchesHash(File, Sha, &bLF) || !LoadText(File, bLF, Text))
                {
                    UE_LOG(LogTemp, Error, TEXT("CyShaderForge Material code %s refused: missing file or hash mismatch"), *RowKey);
                    continue;
                }
                Key += Format + TEXT(":") + RowKey + TEXT("=") + Sha + TEXT(";");
                Set.Add(RowKey, MoveTemp(Text));
            }
            if (Set.IsEmpty()) continue;
            UE_LOG(LogTemp, Display, TEXT("CyShaderForge Material code for %s: %d replacement(s)"), *Format, Set.Num());
            MaterialCode.Add(Format, MoveTemp(Set));
        }
    }

    static void LoadPlatformRules(const FString& Folder, FString& Key)
    {
        TArray<FString> Files;
        IFileManager::Get().FindFiles(Files, *(Folder / TEXT("Rules") / TEXT("*.json")), true, false);
        Files.Sort();
        for (const FString& Name : Files)
        {
            const FString Path = Folder / TEXT("Rules") / Name;
            const FString Format = FPaths::GetBaseFilename(Name);
            const auto Json = ReadJson(Path);
            int32 Schema = 0; const TArray<TSharedPtr<FJsonValue>>* Items = nullptr;
            if (!Json.IsValid() || !Json->TryGetNumberField(TEXT("schemaVersion"), Schema) || Schema != 1 || !Json->TryGetArrayField(TEXT("rules"), Items))
            {
                UE_LOG(LogTemp, Error, TEXT("CyShaderForge rule file %s is invalid and was ignored"), *Path);
                continue;
            }
            TArray<FString> Set;
            for (const auto& Item : *Items)
            {
                const FString Rule = Item.IsValid() ? Item->AsString() : FString();
                if (Rules::IsKnown(Rule)) Set.AddUnique(Rule);
                else UE_LOG(LogTemp, Error, TEXT("CyShaderForge rule '%s' in %s is unknown and was ignored"), *Rule, *Path);
            }
            if (Set.IsEmpty()) continue;
            Key += Format + TEXT("=") + FString::Join(Set, TEXT(",")) + TEXT(";");
            UE_LOG(LogTemp, Display, TEXT("CyShaderForge rules for %s: %s"), *Format, *FString::Join(Set, TEXT(", ")));
            PlatformRules.Add(Format, MoveTemp(Set));
        }
    }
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
        if (!MatchesHash(Root / TEXT("checksums.json"), Validation->GetStringField(TEXT("checksums_sha256")))) { Error = TEXT("scene evidence index changed"); return false; }
        const auto Checks = ReadJson(Root / TEXT("checksums.json"));
        if (!Checks.IsValid()) { Error = TEXT("missing scene evidence index"); return false; }
        for (const auto& Pair : Checks->Values)
        {
            FString File = FPaths::ConvertRelativePathToFull(Root / FString(*Pair.Key)); FPaths::NormalizeFilename(File);
            if (FString(*Pair.Key).Contains(TEXT("..")) || !File.StartsWith(Root + TEXT("/")) || !MatchesHash(File, Pair.Value->AsString())) { Error = TEXT("scene evidence changed: ") + Pair.Key; return false; }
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
                         : MatchesHash(Root / TEXT("request.json"), Receipt->GetStringField(TEXT("request_sha256"))));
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
        bool bLF = false;
        if (!MatchesHash(Path, Row->GetStringField(TEXT("candidate_sha256")), &bLF)) { Error = TEXT("override source hash mismatch"); return false; }
        if (!LoadText(Path, bLF, Override.Candidate)) { Error = TEXT("cannot read override source"); return false; }
        const TSharedPtr<FJsonObject>* Validation = nullptr;
        const bool bEvidence = Row->TryGetObjectField(TEXT("validation"), Validation) && Validation->IsValid();
        if (Override.State == TEXT("host_validated") && !bEvidence) { Error = TEXT("host_validated override without its evidence"); return false; }
        return !bEvidence || CheckEvidence(Row, Folder, Override, Error);
    }

    FString PreprocessAvailabilityError()
    {
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION == 5
        const IConsoleVariable* JobCache = IConsoleManager::Get().FindConsoleVariable(TEXT("r.ShaderCompiler.JobCache"));
        if (!JobCache || JobCache->GetInt() == 0)
            return TEXT("UE 5.5 requires r.ShaderCompiler.JobCache=1 for CyShaderForge preprocessing hooks");
#endif
        return FString();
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
                ManifestHash = HashTextFile(ManifestPath);
                for (const auto& Value : *Rows)
                {
                    FOverride Override; FString Error;
                    if (LoadOverride(Value->AsObject(), Folder, Override, Error)) Overrides.Add(MoveTemp(Override));
                    else Reject(Override.Context, Error);
                }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge overrides: %d loaded, %d rejected"), Overrides.Num(), Rejected.Num());
            }
        }
        {
            FString Key;
            LoadPlatformRules(Folder, Key);
            LoadMaterialCode(Folder, Key);
            if (!Key.IsEmpty()) RulesHash = HashText(Key + Rules::Version());
        }
        FParse::Value(FCommandLine::Get(), TEXT("CysfCaptureDir="), CaptureRoot);
        FParse::Value(FCommandLine::Get(), TEXT("CysfShaderFilter="), Filter);
        FParse::Value(FCommandLine::Get(), TEXT("CysfShaderFormat="), CaptureFormat);
        FParse::Value(FCommandLine::Get(), TEXT("CysfAuditDir="), AuditRoot);
#if CYSF_ENGINE_HOOKS
        const FString PreprocessError = PreprocessAvailabilityError();
        // In UE 5.5, disabling this cache moves preprocessing into ShaderCompileWorker,
        // outside this process and its hook. UE 5.6+ always preprocesses before submission.
        if (!PreprocessError.IsEmpty())
        {
            if (!Overrides.IsEmpty() || !CaptureRoot.IsEmpty() || !PlatformRules.IsEmpty() || !MaterialCode.IsEmpty())
            {
                UE_LOG(LogTemp, Error, TEXT("CyShaderForge: %s; overrides, rules, Material replacements and captures are refused"), *PreprocessError);
                for (const FOverride& Override : Overrides) Reject(Override.Context, PreprocessError);
                Overrides.Empty(); CaptureRoot.Empty(); PlatformRules.Empty(); MaterialCode.Empty();
                ManifestHash.Empty(); RulesHash.Empty();
                if (CookInvocation()) FPlatformMisc::RequestExitWithStatus(false, 1);
            }
        }
        if (!AuditRoot.IsEmpty())
        {
            AuditRoot=FPaths::ConvertRelativePathToFull(AuditRoot);
            // The same path can be given to every cook: an existing folder gets one dated
            // subfolder per session, so two cooks never mix their reports.
            if (IFileManager::Get().DirectoryExists(*AuditRoot))
                AuditRoot = AuditRoot / FDateTime::Now().ToString(TEXT("%Y.%m.%d-%H.%M.%S")) + FString::Printf(TEXT("-%u"), FPlatformProcess::GetCurrentProcessId());
            IFileManager::Get().MakeDirectory(*AuditRoot,true);
            UE_LOG(LogTemp, Display, TEXT("CyShaderForge audit folder: %s"), *AuditRoot);
            auto Session=MakeShared<FJsonObject>(); Session->SetNumberField(TEXT("schemaVersion"),1);
            Session->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());
            Session->SetBoolField(TEXT("cook"),CookInvocation()); Session->SetBoolField(TEXT("engine_hooks_compiled"),true);
            Session->SetBoolField(TEXT("preprocess_available"),PreprocessError.IsEmpty());
            Session->SetStringField(TEXT("preprocess_error"),PreprocessError);
            Session->SetStringField(TEXT("identity_codec"),ContextIdentityCodec);
            Session->SetStringField(TEXT("override_manifest_sha256"),ManifestHash);
            auto RuleSets = MakeShared<FJsonObject>();
            for (const auto& Pair : PlatformRules)
            {
                TArray<TSharedPtr<FJsonValue>> Names;
                for (const FString& Rule : Pair.Value) Names.Add(MakeShared<FJsonValueString>(Rule));
                RuleSets->SetArrayField(Pair.Key, Names);
            }
            Session->SetObjectField(TEXT("platform_rules"),RuleSets); Session->SetStringField(TEXT("rules_key"),RulesHash);
            auto MaterialSets = MakeShared<FJsonObject>();
            for (const auto& Pair : MaterialCode) MaterialSets->SetNumberField(Pair.Key, Pair.Value.Num());
            Session->SetObjectField(TEXT("material_code"),MaterialSets);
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
            if (!WriteJson(AuditRoot/TEXT("session.json"),Session)) UE_LOG(LogTemp, Error, TEXT("CyShaderForge could not write the audit session in %s"), *AuditRoot);
            if (FParse::Param(FCommandLine::Get(),TEXT("CysfFreshShaderKey"))) AuditKey=HashText(AuditRoot);
        }
        KeyHandle = CysfEngine::ShaderMapKey().AddLambda([](FString& Key)
        {
            if (!ManifestHash.IsEmpty()) Key += TEXT("_CYSF_") + ManifestHash;
            // The engine does not pass the platform here: a rule file changes every
            // platform's key (one recompile, identical output off its format).
            if (!RulesHash.IsEmpty()) Key += TEXT("_CYSFR_") + RulesHash;
            if (!AuditKey.IsEmpty()) Key += TEXT("_CYSF_AUDIT_") + AuditKey;
        });
        PreprocessedHandle = CysfEngine::Preprocessed().AddLambda([](FShaderCompileJob& Job)
        {
            if (!Job.PreprocessOutput.GetSucceeded()) return;
            const FString Name = Job.Input.ShaderName + TEXT(" ") + Job.Input.DebugGroupName + TEXT(" ") + Job.Input.VirtualSourceFilePath;
            const FString Format = Job.Input.ShaderFormat.ToString();
            const bool bCapture = !CaptureRoot.IsEmpty() && !Filter.IsEmpty() && Name.Contains(Filter) &&
                (CaptureFormat.IsEmpty() || Format == CaptureFormat);
            const TArray<FString>* FormatRules = PlatformRules.Find(Format);
            const TMap<FString, FString>* FormatCode = MaterialCode.Find(Format);
            if (!bCapture && Overrides.IsEmpty() && !FormatRules && !FormatCode) return;
            FString Context, IdentityError;
            if ((bCapture || !Overrides.IsEmpty() || !AuditRoot.IsEmpty()) && !ContextIdentity(Job, Context, IdentityError))
            {
                UE_LOG(LogTemp, Error, TEXT("CyShaderForge compiler context refused: %s"), *IdentityError);
                return;
            }
            if (bCapture)
            {
                FScopeLock Guard(&CaptureMutex); FString Error;
                const FString Destination = CaptureRoot / Context;
                if (!IFileManager::Get().DirectoryExists(*Destination) && !CaptureJob(Job, Destination, Error, true)) { UE_LOG(LogTemp, Warning, TEXT("CyShaderForge capture: %s"), *Error); }
            }
            for (const FOverride& Override : Overrides)
            {
                if (Override.Context != Context || Override.Engine != FEngineVersion::Current().ToString()) continue;
                const FString Original = SourceText(Job.PreprocessOutput);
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
                    if (!WriteJson(AuditRoot/(TEXT("applied-")+Context+TEXT(".json")),Event)) UE_LOG(LogTemp, Error, TEXT("CyShaderForge could not write the override audit of %s"), *Context);
                }
                { FScopeLock Guard(&CaptureMutex); AppliedContexts.Add(Context); }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge override applied: %s"), *Context);
                break;
            }
            // Material code replacement then platform rules run after an exact override, on
            // whatever source this job now has (an override's own Material code never matches).
            if (!FormatRules && !FormatCode) return;
            FString Source = SourceText(Job.PreprocessOutput);
            const FString ShaderType = Job.Key.ShaderType ? Job.Key.ShaderType->GetName() : *Job.Input.ShaderName;
            TArray<FString> Applied;
            if (FormatCode && ShaderType.StartsWith(TEXT("TMobileBasePassPS"), ESearchCase::CaseSensitive))
            {
                int32 Start = INDEX_NONE, End = INDEX_NONE;
                FString Reason;
                if (!Rules::FindMaterialFunction(Source, Start, End)) Reason = TEXT("no single CalcPixelMaterialInputs");
                else
                {
                    const FString CodeKey = HashText(Rules::NormalizeMaterialFunction(Source.Mid(Start, End - Start)));
                    if (const FString* Replacement = FormatCode->Find(CodeKey))
                    {
                        Source = Source.Left(Start) + *Replacement + Source.Mid(End);
                        Applied.Add(TEXT("material-code:") + CodeKey.Left(16));
                    }
                    else Reason = TEXT("no replacement for this Material code");
                }
                FScopeLock Guard(&CaptureMutex);
                FRuleStats& Stats = RuleStats.FindOrAdd(Format + TEXT("/material-code"));
                if (Reason.IsEmpty()) ++Stats.Applied; else ++Stats.Skipped.FindOrAdd(Reason);
            }
            for (const FString& Rule : FormatRules ? *FormatRules : TArray<FString>())
            {
                FString Reason;
                const bool bApplied = Rules::Apply(Rule, ShaderType, Source, Reason);
                {
                    FScopeLock Guard(&CaptureMutex);
                    FRuleStats& Stats = RuleStats.FindOrAdd(Format + TEXT("/") + Rule);
                    if (bApplied) ++Stats.Applied; else ++Stats.Skipped.FindOrAdd(Reason);
                }
                if (bApplied) Applied.Add(Rule);
            }
            if (Applied.IsEmpty()) return;
            const auto Text = StringCast<FShaderSource::CharType>(*Source, Source.Len());
            Job.PreprocessOutput.EditSource().Set(FShaderSource::FViewType(Text.Get(), Text.Length()));
            Job.bInputHashSet=false;
            Job.Input.Hash=FShaderCompilerInputHash::Zero;
            if (!AuditRoot.IsEmpty())
            {
                FScopeLock Guard(&CaptureMutex);
                auto Event=MakeShared<FJsonObject>(); Event->SetNumberField(TEXT("schemaVersion"),1);
                TArray<TSharedPtr<FJsonValue>> Names;
                for (const FString& Rule : Applied) Names.Add(MakeShared<FJsonValueString>(Rule));
                Event->SetStringField(TEXT("context_id"),Context); Event->SetStringField(TEXT("shader_format"),Format);
                Event->SetArrayField(TEXT("rules"),Names); Event->SetStringField(TEXT("result_sha256"),HashText(Source));
                Event->SetBoolField(TEXT("cook"),CookInvocation()); Event->SetStringField(TEXT("shader_type"),ShaderType);
                Event->SetStringField(TEXT("debug_group"),Job.Input.DebugGroupName);
                if (!WriteJson(AuditRoot/(TEXT("rule-")+Context+TEXT(".json")),Event)) UE_LOG(LogTemp, Error, TEXT("CyShaderForge could not write the rule audit of %s"), *Context);
            }
        });
#else
        if (!Overrides.IsEmpty() || !CaptureRoot.IsEmpty() || !PlatformRules.IsEmpty() || !MaterialCode.IsEmpty())
        {
            // Nothing can be substituted without the RenderCore extension: say so loudly, keep the editor usable.
            UE_LOG(LogTemp, Error, TEXT("CyShaderForge: %d override(s), %d rule file(s)/capture request ignored; automatic captures, cook overrides and platform rules require the compiled RenderCore source extension"), Overrides.Num(), PlatformRules.Num());
            Overrides.Empty(); CaptureRoot.Empty(); PlatformRules.Empty(); MaterialCode.Empty(); RulesHash.Empty();
        }
#endif
    }
    void RemoveHooks()
    {
#if CYSF_ENGINE_HOOKS
        CysfEngine::Preprocessed().Remove(PreprocessedHandle); CysfEngine::ShaderMapKey().Remove(KeyHandle);
        {
            FScopeLock Guard(&CaptureMutex);
            auto Status = MakeShared<FJsonObject>(); Status->SetNumberField(TEXT("schemaVersion"), 1);
            for (const auto& Pair : RuleStats)
            {
                int32 Skipped = 0; auto Reasons = MakeShared<FJsonObject>();
                for (const auto& Reason : Pair.Value.Skipped) { Skipped += Reason.Value; Reasons->SetNumberField(Reason.Key, Reason.Value); }
                UE_LOG(LogTemp, Display, TEXT("CyShaderForge rule %s: applied to %d job(s), %d left unchanged"), *Pair.Key, Pair.Value.Applied, Skipped);
                auto Item = MakeShared<FJsonObject>(); Item->SetNumberField(TEXT("applied"), Pair.Value.Applied); Item->SetObjectField(TEXT("skipped"), Reasons);
                Status->SetObjectField(Pair.Key, Item);
            }
            if (!AuditRoot.IsEmpty() && (!PlatformRules.IsEmpty() || !MaterialCode.IsEmpty())) WriteJson(AuditRoot / TEXT("rules-status.json"), Status);
        }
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
        PlatformRules.Empty(); MaterialCode.Empty(); RuleStats.Empty(); RulesHash.Empty();
    }
}
