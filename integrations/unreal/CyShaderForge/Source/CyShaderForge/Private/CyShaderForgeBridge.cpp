#include "CyShaderForgeBridge.h"
#include "CyShaderForgeCompat.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformMisc.h"
#include "Interfaces/ITargetPlatformManagerModule.h"
#include "Interfaces/IShaderFormat.h"
#include "Internationalization/Regex.h"
#include "Misc/EngineVersion.h"
#include "Misc/Compression.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/MemoryReader.h"
#include "Serialization/MemoryWriter.h"
#include "Shader.h"
#include "ShaderCompiler.h"
#include "ShaderCompilerJobTypes.h"
#include "ShaderCompilerCommon.h"
#include "ShaderPreprocessTypes.h"
#include "GlobalShader.h"
#include "VertexFactory.h"
#include "openssl/sha.h"
#if __has_include("CyShaderForgeHooks.h")
#include "CyShaderForgeHooks.h"
#endif

namespace CyShaderForge
{
    static bool HasEntryDefinition(const FString& Source, const FString& Entry)
    {
        FString Code = Source;
        int32 State = 0; TCHAR Quote = 0;
        for (int32 Index = 0; Index < Source.Len(); ++Index)
        {
            const TCHAR Ch = Source[Index];
            const TCHAR Next = Index + 1 < Source.Len() ? Source[Index + 1] : 0;
            if (State == 1 && (Ch == TEXT('\r') || Ch == TEXT('\n'))) State = 0;
            if (State == 2 && Ch == TEXT('*') && Next == TEXT('/'))
            {
                Code[Index] = Code[Index + 1] = TEXT(' '); ++Index; State = 0; continue;
            }
            if (State == 3)
            {
                Code[Index] = TEXT(' ');
                if (Ch == TEXT('\\') && Next) { Code[++Index] = TEXT(' '); continue; }
                if (Ch == Quote) State = 0;
                continue;
            }
            if (State == 0 && Ch == TEXT('/') && (Next == TEXT('/') || Next == TEXT('*')))
            {
                State = Next == TEXT('/') ? 1 : 2;
                Code[Index] = Code[Index + 1] = TEXT(' '); ++Index; continue;
            }
            if (State == 0 && (Ch == TCHAR(34) || Ch == TCHAR(39)))
            {
                Quote = Ch; State = 3; Code[Index] = TEXT(' '); continue;
            }
            if (State) Code[Index] = TEXT(' ');
        }
        const FRegexPattern Start(FString::Printf(TEXT("\\b%s\\s*\\("), *Entry));
        const FRegexPattern End(TEXT("^\\s*(?::\\s*[A-Za-z_][A-Za-z0-9_]*)?\\s*\\{"));
        FRegexMatcher Match(Start, Code);
        while (Match.FindNext())
        {
            int32 Cursor = Match.GetMatchEnding(), Depth = 1;
            while (Cursor < Code.Len() && Depth)
            {
                Depth += (Code[Cursor] == TEXT('(')) - (Code[Cursor] == TEXT(')')); ++Cursor;
            }
            if (!Depth)
            {
                FRegexMatcher Tail(End, Code.Mid(Cursor));
                if (Tail.FindNext()) return true;
            }
        }
        return false;
    }
    bool WriteJson(const FString& File, const TSharedRef<FJsonObject>& Value)
    {
        FString Text;
        const auto Writer = TJsonWriterFactory<>::Create(&Text);
        return FJsonSerializer::Serialize(Value, Writer) && FFileHelper::SaveStringToFile(Text, *File, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
    }
    TSharedPtr<FJsonObject> ReadJson(const FString& File)
    {
        FString Text; TSharedPtr<FJsonObject> Value;
        if (!FFileHelper::LoadFileToString(Text, *File) || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Value)) return nullptr;
        return Value;
    }
    FString HashBytes(const TArray<uint8>& Bytes)
    {
        uint8 Hash[SHA256_DIGEST_LENGTH];
        SHA256(Bytes.GetData(), Bytes.Num(), Hash);
        return BytesToHex(Hash, SHA256_DIGEST_LENGTH).ToLower();
    }
    FString HashFile(const FString& File)
    {
        TArray<uint8> Bytes;
        if (!FFileHelper::LoadFileToArray(Bytes, *File)) return FString();
        return HashBytes(Bytes);
    }
    FString HashText(const FString& Text)
    {
        const FTCHARToUTF8 Utf8(*Text);
        TArray<uint8> Bytes; Bytes.Append(reinterpret_cast<const uint8*>(Utf8.Get()), Utf8.Length());
        return HashBytes(Bytes);
    }
    static TSharedRef<FJsonObject> CompilerContext(const FShaderCompileJob& Job)
    {
        auto Result=MakeShared<FJsonObject>(); Result->SetStringField(TEXT("shader_format"),Job.Input.ShaderFormat.ToString());
        Result->SetStringField(TEXT("engine_build_sha256"),HashFile(FPaths::EngineDir()/TEXT("Build/Build.version")));
        Result->SetStringField(TEXT("rendercore_sha256"),HashFile(FModuleManager::Get().GetModuleFilename(TEXT("RenderCore"))));
        if (const auto* Format=GetTargetPlatformManagerRef().FindShaderFormat(Job.Input.ShaderFormat)) Result->SetNumberField(TEXT("format_version"),Format->GetVersion(Job.Input.ShaderFormat));
        FShaderCompilerEnvironment Environment=Job.Input.Environment;
        if (Job.Input.SharedEnvironment.IsValid()) Environment.Merge(*Job.Input.SharedEnvironment);
        TArray<TSharedPtr<FJsonValue>> Flags,Outputs;
        Environment.CompilerFlags.Iterate([&Flags](uint32 Flag) { Flags.Add(MakeShared<FJsonValueNumber>(Flag)); });
        for (const FString& Output:Job.Input.UsedOutputs) Outputs.Add(MakeShared<FJsonValueString>(Output));
        Result->SetArrayField(TEXT("flag_ids"),Flags); Result->SetArrayField(TEXT("used_outputs"),Outputs); Result->SetBoolField(TEXT("shader_pipeline"),Job.Input.bCompilingForShaderPipeline);
        auto Modules=MakeShared<FJsonObject>(); TArray<FModuleStatus> Status; FModuleManager::Get().QueryModules(Status);
        for (const auto& Module:Status) if (Module.bIsLoaded && Module.Name.Contains(TEXT("ShaderFormat"))) Modules->SetStringField(Module.Name,HashFile(Module.FilePath));
        Result->SetObjectField(TEXT("compiler_modules"),Modules); return Result;
    }
    // Unreal caches a wide copy of the source on the first GetSourceViewWide() and never
    // refreshes it; the in-process Vulkan compile reads that copy. Reading through it before a
    // substitution leaves a stale original behind (a rule after an override saw the original),
    // so the plugin always reads the native view.
    FString SourceText(const FShaderPreprocessOutput& Output)
    {
        const FShaderSource::FViewType View = Output.GetSourceView();
        return FString(View.Len(), View.GetData());
    }
    FString ContextIdentity(FShaderCompileJob& Job)
    {
        FShaderCompilerInput Input = Job.Input;
        if (Input.SharedEnvironment.IsValid()) Input.Environment.Merge(*Input.SharedEnvironment);
        Input.SharedEnvironment.SafeRelease(); Input.Hash = FShaderCompilerInputHash::Zero;
        Input.DumpDebugInfoRootPath.Empty(); Input.DumpDebugInfoPath.Empty(); Input.DebugDescription.Empty();
        Input.DebugInfoFlags = EShaderDebugInfoFlags::Default;
        Input.ExtraSettings.bExtractShaderSource = false;
        Input.Environment.CompilerFlags.Remove(CFLAG_DisableSourceStripping);
        TArray<uint8> Bytes;
        FMemoryWriter Writer(Bytes);
        FString Version = FEngineVersion::Current().ToString();
        FString Source = SourceText(Job.PreprocessOutput);
        FString Type = Job.Key.ShaderType ? Job.Key.ShaderType->GetName() : *Job.Input.ShaderName;
        FString VF = Job.Key.VFType ? Job.Key.VFType->GetName() : TEXT("");
        uint32 FormatVersion = GetTargetPlatformManagerRef().FindShaderFormat(Input.ShaderFormat)->GetVersion(Input.ShaderFormat);
        Writer << Version << FormatVersion << Type << VF << Job.Key.PermutationId << Input << Source;
        return HashBytes(Bytes);
    }
    FString Family(const FShaderType* Type)
    {
        if (!Type) return TEXT("other");
        if (Type->GetGlobalShaderType()) return TEXT("global");
        if (Type->GetMaterialShaderType()) return TEXT("material");
        if (Type->GetMeshMaterialShaderType()) return TEXT("mesh_material");
        if (Type->GetNiagaraShaderType()) return TEXT("niagara");
        if (Type->GetOpenColorIOShaderType()) return TEXT("ocio");
        if (Type->GetComputeKernelShaderType()) return TEXT("compute_kernel");
        return TEXT("other");
    }
    FString Stage(EShaderFrequency Frequency)
    {
        switch (Frequency)
        {
        case SF_Vertex: return TEXT("vertex"); case SF_Pixel: return TEXT("pixel");
        case SF_Geometry: return TEXT("geometry"); case SF_Compute: return TEXT("compute");
        case SF_Mesh: return TEXT("mesh"); case SF_Amplification: return TEXT("amplification");
        case SF_RayGen: return TEXT("raygeneration"); case SF_RayMiss: return TEXT("miss");
        case SF_RayHitGroup: return TEXT("hitgroup"); case SF_RayCallable: return TEXT("callable");
        case SF_WorkGraphRoot: return TEXT("workgraph_root"); case SF_WorkGraphComputeNode: return TEXT("workgraph_compute_node");
        default: return FString::Printf(TEXT("frequency_%d"), int32(Frequency));
        }
    }
    TSharedRef<FJsonObject> Catalog()
    {
        auto Result = MakeShared<FJsonObject>();
        Result->SetBoolField(TEXT("engine_hooks_compiled"),HasEngineHooks());
        Result->SetBoolField(TEXT("installed_engine"),IFileManager::Get().FileExists(*(FPaths::EngineDir()/TEXT("Build/InstalledBuild.txt"))));
        Result->SetStringField(TEXT("scene_substitution"),TEXT("isolated_editor_inline_code_v1"));
        Result->SetNumberField(TEXT("schemaVersion"), 1);
        Result->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
        Result->SetStringField(TEXT("engine_build_sha256"),HashFile(FPaths::EngineDir()/TEXT("Build/Build.version")));
        Result->SetStringField(TEXT("rendercore_sha256"),HashFile(FModuleManager::Get().GetModuleFilename(TEXT("RenderCore"))));
        TArray<TSharedPtr<FJsonValue>> Types, Factories, Pipelines;
        for (auto* Link = FShaderType::GetTypeList(); Link; Link = Link->Next())
        {
            const FShaderType* Type = **Link; auto Row = MakeShared<FJsonObject>();
            Row->SetStringField(TEXT("name"), Type->GetName()); Row->SetStringField(TEXT("family"), Family(Type));
            Row->SetStringField(TEXT("stage"), Stage(Type->GetFrequency()));
            Row->SetStringField(TEXT("virtual_source"), Type->GetShaderFilename());
            Row->SetStringField(TEXT("entry"), Type->GetFunctionName());
            Row->SetNumberField(TEXT("permutation_count"), Type->GetPermutationCount());
            Types.Add(MakeShared<FJsonValueObject>(Row));
        }
        for (auto* Link = FVertexFactoryType::GetTypeList(); Link; Link = Link->Next()) Factories.Add(MakeShared<FJsonValueString>((**Link)->GetName()));
        for (auto* Link = FShaderPipelineType::GetTypeList(); Link; Link = Link->Next()) Pipelines.Add(MakeShared<FJsonValueString>((**Link)->GetName()));
        Result->SetArrayField(TEXT("shader_types"), Types); Result->SetArrayField(TEXT("vertex_factories"), Factories); Result->SetArrayField(TEXT("pipelines"), Pipelines);
        TArray<TSharedPtr<FJsonValue>> Formats;
        for (const IShaderFormat* Compiler : GetTargetPlatformManagerRef().GetShaderFormats())
        {
            TArray<FName> Names; Compiler->GetSupportedFormats(Names);
            for (FName Name : Names) Formats.Add(MakeShared<FJsonValueString>(Name.ToString()));
        }
        Result->SetArrayField(TEXT("shader_formats"), Formats);
        // Catalog membership is not a claim that every permutation is applicable or replayable.
        Result->SetBoolField(TEXT("outputs_validated"), false);
#if __has_include("CyShaderForgeHooks.h")
        Result->SetBoolField(TEXT("engine_hooks"), true);
#else
        Result->SetBoolField(TEXT("engine_hooks"), false);
#endif
        return Result;
    }
    bool CaptureJob(FShaderCompileJob& Job, const FString& Destination, FString& Error, bool bBeforeStrip)
    {
        if (IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Choose a new capture directory"); return false; }
        if (!Job.PreprocessOutput.GetSucceeded()) { Error = TEXT("Cannot capture a failed preprocess job"); return false; }
        IFileManager::Get().MakeDirectory(*Destination, true);
        Job.PreprocessOutput.EditSource().Decompress();
        FString Source = SourceText(Job.PreprocessOutput);
        if (!FFileHelper::SaveStringToFile(Source, *(Destination / TEXT("source.hlsl")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM)) return false;
        auto Files = MakeShared<FJsonObject>();
        Files->SetStringField(TEXT("source.hlsl"), HashFile(Destination / TEXT("source.hlsl")));
        // Flatten the shared environment before using Unreal's own worker-input codec.
        FShaderCompilerInput SavedInput = Job.Input;
        if (Job.Input.SharedEnvironment.IsValid()) Job.Input.Environment.Merge(*Job.Input.SharedEnvironment);
        Job.Input.SharedEnvironment.SafeRelease();
        TArray<uint8> Bytes;
        { FMemoryWriter Writer(Bytes); Job.SerializeWorkerInput(Writer); }
        Job.Input = MoveTemp(SavedInput);
        if (!FFileHelper::SaveArrayToFile(Bytes, *(Destination / TEXT("job.bin")))) return false;
        Files->SetStringField(TEXT("job.bin"), HashBytes(Bytes));
        if (Job.SecondaryPreprocessOutput.IsValid())
        {
            Job.SecondaryPreprocessOutput->EditSource().Decompress();
            FString Secondary = SourceText(*Job.SecondaryPreprocessOutput);
            FFileHelper::SaveStringToFile(Secondary, *(Destination / TEXT("secondary.hlsl")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
            Files->SetStringField(TEXT("secondary.hlsl"), HashFile(Destination / TEXT("secondary.hlsl")));
        }
        auto Result = MakeShared<FJsonObject>(); auto Selection = MakeShared<FJsonObject>();
        Selection->SetStringField(TEXT("shader_type"), Job.Key.ShaderType ? Job.Key.ShaderType->GetName() : *Job.Input.ShaderName);
        Selection->SetStringField(TEXT("family"), Family(Job.Key.ShaderType));
        Selection->SetStringField(TEXT("vertex_factory"), Job.Key.VFType ? Job.Key.VFType->GetName() : TEXT(""));
        Selection->SetNumberField(TEXT("permutation_id"), Job.Key.PermutationId);
        Selection->SetStringField(TEXT("stage"), Stage(Job.Input.Target.GetFrequency()));
        Selection->SetStringField(TEXT("entry"), Job.Input.EntryPointName);
        Selection->SetStringField(TEXT("virtual_source"), Job.Input.VirtualSourceFilePath);
        Selection->SetStringField(TEXT("shader_format"), Job.Input.ShaderFormat.ToString());
        Selection->SetStringField(TEXT("debug_group"), Job.Input.DebugGroupName);
        // GlobalBeginCompileShader retains the pipeline as a complete debug-group path
        // component even when no debug dump is written. Never infer from a substring.
        TArray<FString> Group; Job.Input.DebugGroupName.ParseIntoArray(Group,TEXT("/"));
        for (auto* Link=FShaderPipelineType::GetTypeList();Link;Link=Link->Next())
            if (Group.Contains((**Link)->GetName())) Selection->SetStringField(TEXT("shader_pipeline"),(**Link)->GetName());
        Result->SetNumberField(TEXT("schemaVersion"), 1); Result->SetStringField(TEXT("producer"), TEXT("CyShaderForge.Unreal"));
        Result->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
        Result->SetStringField(TEXT("codec"), TEXT("FShaderCompileJob.SerializeWorkerInput"));
        Result->SetObjectField(TEXT("selection"), Selection); Result->SetObjectField(TEXT("files"), Files);
        Result->SetStringField(TEXT("source"), TEXT("source.hlsl")); Result->SetStringField(TEXT("context"), TEXT("job.bin"));
        Result->SetStringField(TEXT("context_id"), ContextIdentity(Job));
        Result->SetStringField(TEXT("identity_codec"), TEXT("cysf-ue-input-v1"));
        Result->SetObjectField(TEXT("compiler_context"),CompilerContext(Job));
        Result->SetStringField(TEXT("preprocess_phase"),bBeforeStrip ? TEXT("before_strip") : TEXT("ready_for_compiler"));
        Result->SetBoolField(TEXT("secondary"), Job.SecondaryPreprocessOutput.IsValid());
        Result->SetBoolField(TEXT("outputs_validated"), false); Result->SetBoolField(TEXT("standalone_replay_ready"), false);
        Result->SetStringField(TEXT("execution_route"), TEXT("unreal_host"));
        FShaderCompilerEnvironment Environment = Job.Input.Environment;
        if (Job.Input.SharedEnvironment.IsValid()) Environment.Merge(*Job.Input.SharedEnvironment);
        auto Layouts = MakeShared<FJsonObject>();
        for (const auto& Buffer : Environment.UniformBufferMap) Layouts->SetNumberField(Buffer.Key, Buffer.Value.LayoutHash);
        Result->SetObjectField(TEXT("uniform_buffer_layouts"), Layouts);
        FFileHelper::SaveStringToFile(Environment.GetDefinitionsAsCommentedCode(), *(Destination / TEXT("defines.txt")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
        Files->SetStringField(TEXT("defines.txt"), HashFile(Destination / TEXT("defines.txt")));
        auto Includes = MakeShared<FJsonObject>();
        for (const auto& Include : Environment.IncludeVirtualPathToContentsMap) Includes->SetStringField(Include.Key, Include.Value);
        for (const auto& Include : Environment.IncludeVirtualPathToSharedContentsMap) if (Include.Value.IsValid()) Includes->SetStringField(Include.Key, FString(*Include.Value));
        WriteJson(Destination / TEXT("generated-includes.json"), Includes);
        Files->SetStringField(TEXT("generated-includes.json"), HashFile(Destination / TEXT("generated-includes.json")));
        return WriteJson(Destination / TEXT("capture.json"), Result);
    }
    TSharedRef<FJsonObject> Bindings(const FShaderCompilerOutput& Output)
    {
        auto Result = MakeShared<FJsonObject>();
        for (const auto& Binding : Output.ParameterMap.GetParameterMap())
        {
            const auto& A = Binding.Value; auto Row = MakeShared<FJsonObject>();
            Row->SetNumberField(TEXT("buffer"), A.BufferIndex); Row->SetNumberField(TEXT("base"), A.BaseIndex);
            Row->SetNumberField(TEXT("size"), A.Size); Row->SetNumberField(TEXT("type"), int32(A.Type));
            Result->SetObjectField(Binding.Key, Row);
        }
        return Result;
    }
    bool CompileCapture(const FString& Capture, const FString& Candidate, const FString& Destination, FString& Error)
    {
        const auto Manifest = ReadJson(Capture / TEXT("capture.json"));
        if (!Manifest.IsValid() || Manifest->GetStringField(TEXT("engine_version")) != FEngineVersion::Current().ToString()) { Error = TEXT("Capture requires the exact Unreal engine build"); return false; }
        if (Manifest->HasTypedField<EJson::Object>(TEXT("compiler_context")))
        {
            const auto Expected=Manifest->GetObjectField(TEXT("compiler_context")); FString Hash;
            if (Expected->TryGetStringField(TEXT("engine_build_sha256"),Hash) && Hash!=HashFile(FPaths::EngineDir()/TEXT("Build/Build.version")))
            { Error=TEXT("Capture Build.version bytes differ; recapture from this exact engine build"); return false; }
            if (Expected->TryGetStringField(TEXT("rendercore_sha256"),Hash) && Hash!=HashFile(FModuleManager::Get().GetModuleFilename(TEXT("RenderCore"))))
            { Error=TEXT("Capture RenderCore binary differs; refusing to deserialize a foreign native compiler context"); return false; }
        }
        for (const auto& File : Manifest->GetObjectField(TEXT("files"))->Values)
        {
            if (FString(*File.Key).Contains(TEXT("..")) || FString(*File.Key).Contains(TEXT(":")) || FString(*File.Key).StartsWith(TEXT("/")) || HashFile(Capture / FString(*File.Key)) != File.Value->AsString()) { Error = TEXT("Capture hash/path mismatch"); return false; }
        }
        if (IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Choose a new compilation directory"); return false; }
        TArray<uint8> Bytes; FString Source;
        if (!FFileHelper::LoadFileToArray(Bytes, *(Capture / TEXT("job.bin"))) || !FFileHelper::LoadFileToString(Source, *Candidate)) { Error = TEXT("Missing compiler context or candidate"); return false; }
        FShaderCompileJob Job;
        { FMemoryReader Reader(Bytes); Job.SerializeWorkerInput(Reader); if (Reader.IsError() || Reader.Tell() != Reader.TotalSize()) { Error = TEXT("Invalid compiler context"); return false; } }
        Job.PreprocessOutput.EditSource().Decompress();
        const auto Converted = StringCast<FShaderSource::CharType>(*Source, Source.Len());
        Job.PreprocessOutput.EditSource().Set(FShaderSource::FViewType(Converted.Get(), Converted.Length()));
        // This mobile compiler asserts when the entry declaration is absent.
        // Reject it as a recorded proposal before entering that platform parser.
        const bool HasEntry = Job.Input.ShaderFormat != FName(TEXT("SF_VULKAN_ES31_ANDROID"))
            || HasEntryDefinition(Source, Job.Input.EntryPointName);
        FString PreprocessPhase,Origin;
        Manifest->TryGetStringField(TEXT("preprocess_phase"),PreprocessPhase); Manifest->TryGetStringField(TEXT("capture_origin"),Origin);
        const bool bBeforeStrip=PreprocessPhase==TEXT("before_strip") || (PreprocessPhase.IsEmpty() && Origin!=TEXT("unreal_debug_dump") && !Job.Input.Environment.CompilerFlags.Contains(CFLAG_DisableSourceStripping));
        if (HasEntry && bBeforeStrip && !Job.Input.Environment.CompilerFlags.Contains(CFLAG_DisableSourceStripping))
        {
#if __has_include("CyShaderForgeHooks.h")
            // Root metadata is not part of the worker-input codec; restore it from
            // the registered shader type before recomputing the native input hash.
            const FString Name=Manifest->GetObjectField(TEXT("selection"))->GetStringField(TEXT("shader_type"));
            if (const auto* ShaderType=FShaderType::GetShaderTypeByName(*Name)) Job.Input.RootParametersStructure=ShaderType->GetRootParametersMetadata();
            CysfEngine::FinalizeCaptured(Job);
#else
            Error=TEXT("This before-strip native capture requires the source-engine FinalizeCaptured extension"); return false;
#endif
        }
        IFileManager::Get().MakeDirectory(*Destination, true);
        const double CompilerStarted=FPlatformTime::Seconds();
        if (HasEntry)
        {
        #if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 8
            CompileShader(GetTargetPlatformManagerRef().GetShaderFormats(), Job);
#else
            CompileShader(GetTargetPlatformManagerRef().GetShaderFormats(), Job, Destination);
#endif
        }
        else Job.bSucceeded = false;
        const double CompilerMilliseconds=(FPlatformTime::Seconds()-CompilerStarted)*1000.;
        auto Result = MakeShared<FJsonObject>(); TArray<TSharedPtr<FJsonValue>> Diagnostics;
        if (!HasEntry) Diagnostics.Add(MakeShared<FJsonValueString>(TEXT("Missing captured entry-point definition; mobile compiler was not invoked")));
        for (const auto& Diagnostic : Job.Output.Errors) Diagnostics.Add(MakeShared<FJsonValueString>(Diagnostic.GetErrorString()));
        Result->SetNumberField(TEXT("schemaVersion"), 1); Result->SetBoolField(TEXT("compiled"), Job.bSucceeded);
        Result->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
        Result->SetObjectField(TEXT("compiler_context"),CompilerContext(Job));
        Result->SetNumberField(TEXT("compile_ms"),CompilerMilliseconds);
        Result->SetBoolField(TEXT("engine_postprocessed"),HasEntry && !Job.Input.Environment.CompilerFlags.Contains(CFLAG_DisableSourceStripping));
        Result->SetStringField(TEXT("context_id"), Manifest->GetStringField(TEXT("context_id")));
        Result->SetStringField(TEXT("candidate_sha256"), HashFile(Candidate));
        Result->SetArrayField(TEXT("diagnostics"), Diagnostics); Result->SetObjectField(TEXT("bindings"), Bindings(Job.Output));
        Result->SetBoolField(TEXT("outputs_validated"), false); Result->SetBoolField(TEXT("benchmarked"), false);
        if (Job.bSucceeded)
        {
            const auto Code = Job.Output.ShaderCode.GetReadView();
            TArray<uint8> Uncompressed;
            if (Job.Output.ShaderCode.IsCompressed())
            {
                const int32 Size = Job.Output.ShaderCode.GetUncompressedSize();
                if (Size <= 0 || Size > 64 * 1024 * 1024) { Error = TEXT("Unsupported shader code size"); return false; }
                Uncompressed.SetNumUninitialized(Size);
                if (!FCompression::UncompressMemory(Job.Output.ShaderCode.GetCompressionFormat(), Uncompressed.GetData(), Size, Code.GetData(), Code.Num()))
                { Error = TEXT("Could not decompress native shader code"); return false; }
            }
            const TConstArrayView<uint8> Executable = Uncompressed.IsEmpty() ? Code : TConstArrayView<uint8>(Uncompressed.GetData(), Uncompressed.Num());
            if (!FFileHelper::SaveArrayToFile(Executable, *(Destination / TEXT("shader.uebin")))) { Error = TEXT("Could not save compiled code"); return false; }
            Result->SetStringField(TEXT("artifact_encoding"), TEXT("uncompressed_rhi_shader_code_v1"));
            Result->SetBoolField(TEXT("compiler_output_compressed"), Job.Output.ShaderCode.IsCompressed());
            Result->SetStringField(TEXT("artifact_sha256"), HashFile(Destination / TEXT("shader.uebin")));
            Result->SetStringField(TEXT("output_hash"), Job.Output.OutputHash.ToString());
        }
        // A shader syntax rejection is a recorded experiment, not a transport failure.
        return WriteJson(Destination / TEXT("compilation.json"), Result);
    }
    bool ExportGlobal(const FString& TypeName, int32 Permutation, const FString& Destination, FString& Error, const FString& Format)
    {
        const EShaderPlatform Platform = Format.IsEmpty() ? GMaxRHIShaderPlatform : ShaderFormatToLegacyShaderPlatform(FName(*Format));
        if (Platform == SP_NumPlatforms || (!Format.IsEmpty() && !GetTargetPlatformManagerRef().FindShaderFormat(FName(*Format))))
        { Error = TEXT("Shader format is not supported by this engine installation"); return false; }
        FShaderType* Type = FShaderType::GetShaderTypeByName(*TypeName);
        if (!Type || !Type->GetGlobalShaderType() || Permutation < 0 || Permutation >= Type->GetPermutationCount()) { Error = TEXT("Unknown global shader or invalid permutation"); return false; }
        if (!Type->GetGlobalShaderType()->ShouldCompilePermutation(Platform, Permutation, EShaderPermutationFlags::HasEditorOnlyData)) { Error = TEXT("Permutation is not applicable on the selected shader platform"); return false; }
        // Reproduce the public global compiler's environment setup without submitting a manager-owned job.
        FShaderCompileJob Job;
        Job.Key = ShaderJobKey(Type, nullptr, Permutation, Platform);
        Type->GetGlobalShaderType()->SetupCompileEnvironment(Platform, Permutation, EShaderPermutationFlags::HasEditorOnlyData, Job.Input.Environment);
        GlobalBeginCompileShader(TEXT("Global"), nullptr, Type, nullptr, Permutation, Type->GetShaderFilename(), Type->GetFunctionName(), FShaderTarget(Type->GetFrequency(), Platform), Job.Input);
        Job.Input.Environment.CompilerFlags.Add(CFLAG_DisableSourceStripping);
        if (!PreprocessShader(&Job)) { Error = TEXT("Global shader preprocessing failed; inspect the engine log"); return false; }
        if (!CaptureJob(Job, Destination, Error)) return false;
        auto Manifest = ReadJson(Destination / TEXT("capture.json"));
        Manifest->SetStringField(TEXT("capture_mode"), Format.IsEmpty() ? TEXT("active_rhi") : TEXT("explicit_target_null_rhi"));
        return WriteJson(Destination / TEXT("capture.json"), Manifest.ToSharedRef());
    }
    bool ImportDebugDump(const FString& Source, const FString& Format, const FString& StageName, const FString& Entry, const FString& DeclaredFamily, const FString& TypeName, const FString& VertexFactory, int32 Permutation, const FString& Destination, FString& Error, const FString& Pipeline)
    {
        FString Code;
        if (!FFileHelper::LoadFileToString(Code, *Source) || !Code.Contains(TEXT("/* BASE64_ENV\n"))) { Error = TEXT("Expected an Unreal debug USF with its serialized environment"); return false; }
        EShaderFrequency Frequency = SF_NumFrequencies;
        for (uint32 Value = 0; Value < uint32(SF_NumFrequencies); ++Value) if (Stage(EShaderFrequency(Value)) == StageName) Frequency = EShaderFrequency(Value);
        const FName ShaderFormat(*Format); const EShaderPlatform Platform = ShaderFormatToLegacyShaderPlatform(ShaderFormat);
        if (Frequency == SF_NumFrequencies || Platform == SP_NumPlatforms || !GetTargetPlatformManagerRef().FindShaderFormat(ShaderFormat)) { Error = TEXT("Unsupported Unreal stage or format"); return false; }
        FShaderCompileJob Job;
        FShaderType* Type = TypeName.IsEmpty() ? nullptr : FShaderType::GetShaderTypeByName(*TypeName);
        if (Type && (Type->GetFrequency() != Frequency || Family(Type) != DeclaredFamily)) { Error = TEXT("Debug selection differs from the registered shader type"); return false; }
        Job.Key = ShaderJobKey(Type, VertexFactory.IsEmpty() ? nullptr : FVertexFactoryType::GetVFByName(FHashedName(*VertexFactory)), Permutation, Platform);
        Job.Input.Target = FShaderTarget(Frequency, Platform); Job.Input.ShaderFormat = ShaderFormat;
        Job.Input.VirtualSourceFilePath = FPaths::ConvertRelativePathToFull(Source); Job.Input.EntryPointName = Entry;
        Job.Input.DebugInfoFlags = EShaderDebugInfoFlags::CompileFromDebugUSF;
        Job.Input.ShaderName = FPaths::GetBaseFilename(Source);
        const int32 DirectStart = Code.Find(TEXT("/* DIRECT COMPILE\n"));
        const int32 DirectEnd = Code.Find(TEXT("\nDIRECT COMPILE */"), ESearchCase::CaseSensitive, ESearchDir::FromStart, DirectStart);
        if (DirectStart == INDEX_NONE || DirectEnd == INDEX_NONE) { Error = TEXT("Debug dump is missing its direct-compile context"); return false; }
        const FString Direct = Code.Mid(DirectStart, DirectEnd - DirectStart);
        FString Name; uint32 Mask = 0;
        if (FParse::Value(*Direct, TEXT("-shaderPlatformName="), Name)) Job.Input.ShaderPlatformName = FName(*Name);
        if (FParse::Value(*Direct, TEXT("-supportedHardwareMask="), Mask)) Job.Input.SupportedHardwareMask = Mask;
        Job.Input.bCompilingForShaderPipeline = FParse::Param(*Direct, TEXT("pipeline"));
        FString Outputs;
        if (FParse::Value(*Direct, TEXT("-usedoutputs="), Outputs)) { Job.Input.bIncludeUsedOutputs = true; Outputs.ParseIntoArray(Job.Input.UsedOutputs, TEXT("+")); }
        Job.Input.Environment.CompilerFlags.Add(CFLAG_DisableSourceStripping);
        if (!PreprocessShader(&Job)) { Error = TEXT("Debug-dump preprocessing failed"); return false; }
        if (!CaptureJob(Job, Destination, Error)) return false;
        auto Manifest = ReadJson(Destination / TEXT("capture.json"));
        Manifest->SetStringField(TEXT("capture_origin"), TEXT("unreal_debug_dump"));
        Manifest->GetObjectField(TEXT("selection"))->SetStringField(TEXT("family"), DeclaredFamily);
        if (!Pipeline.IsEmpty()) Manifest->GetObjectField(TEXT("selection"))->SetStringField(TEXT("shader_pipeline"),Pipeline);
        Manifest->GetObjectField(TEXT("selection"))->SetStringField(TEXT("identity_origin"), TEXT("caller_declared_debug_dump"));
        if (Type) Manifest->GetObjectField(TEXT("selection"))->SetStringField(TEXT("virtual_source"), Type->GetShaderFilename());
        return WriteJson(Destination / TEXT("capture.json"), Manifest.ToSharedRef());
    }
}
