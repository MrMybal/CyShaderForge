#include "CyShaderForgeContextIdentity.h"
#include "Misc/EngineVersion.h"
#include "Runtime/Launch/Resources/Version.h"
#include "Serialization/MemoryWriter.h"
#include "ShaderCompilerCore.h"
#include "ShaderParameterMetadata.h"

namespace CyShaderForge
{
    FString HashBytes(const TArray<uint8>&);

    FString BuildContextIdentity(const FShaderCompilerInput& InInput, const FString& InShaderType,
        const FString& InVertexFactory, int32 Permutation, uint32 FormatVersion, const FString& InSource)
    {
        FShaderCompilerInput Input = InInput;
        if (Input.SharedEnvironment.IsValid()) Input.Environment.Merge(*Input.SharedEnvironment);
        Input.Environment.CompilerFlags.Remove(CFLAG_DisableSourceStripping);

        // Version this explicit compiler contract rather than serializing FShaderCompilerInput:
        // ShaderName, DebugGroupName, dump paths and offline statistics settings are diagnostics.
        // The source is already preprocessed, so use the backend environment dependency codec,
        // which retains compiler arguments, precision flags and resource/binding layouts.
        TArray<uint8> Bytes;
        FMemoryWriter Writer(Bytes);
        FString Codec(ContextIdentityCodec), Version = FEngineVersion::Current().ToString();
        FString Type(InShaderType), Factory(InVertexFactory), Source(InSource);
        FString Format = Input.ShaderFormat.ToString(), PlatformName = Input.ShaderPlatformName.ToString();
        Writer << Codec << Version << Type << Factory << Permutation << FormatVersion;
        Writer << Input.Target << Format << PlatformName << Input.VirtualSourceFilePath << Input.EntryPointName;
        Writer << Input.SupportedHardwareMask << Input.RequiredSymbols;
        Writer << Input.bCompilingForShaderPipeline << Input.bIncludeUsedOutputs << Input.UsedOutputs;
        Writer << Input.ExtraSettings.bMobileMultiView;
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 7
        FString PreferredFormat = Input.PreferredShaderCodeFormat.ToString();
        Writer << PreferredFormat << Input.bBindlessEnabled;
#endif
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 8
        Writer << Input.VSDisallowedUniformBufferNames << Input.NonVSDisallowedUniformBufferNames;
#endif
        uint32 RootLayout = Input.RootParametersStructure ? Input.RootParametersStructure->GetLayoutHash() : 0;
        Writer << RootLayout;
        Input.Environment.SerializeCompilationDependencies(Writer);
        Writer << Source;
        return HashBytes(Bytes);
    }
}
