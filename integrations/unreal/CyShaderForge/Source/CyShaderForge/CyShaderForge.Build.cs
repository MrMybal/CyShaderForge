using UnrealBuildTool;
public class CyShaderForge : ModuleRules
{
    public CyShaderForge(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        // Keep the small independent fixture/bridge translation units separate. Unity
        // builds otherwise merge unrelated internal helpers with identical names.
        bUseUnity = false;
        PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine", "RenderCore", "RHI", "Json" });
        PrivateDependencyModuleNames.AddRange(new[] { "Projects", "UnrealEd", "AssetRegistry", "TargetPlatform", "ShaderCompilerCommon", "Renderer", "ToolMenus", "Slate", "SlateCore", "SlateRHIRenderer", "UMG", "LevelEditor" });
        AddEngineThirdPartyPrivateStaticDependencies(Target, "OpenSSL");
    }
}
