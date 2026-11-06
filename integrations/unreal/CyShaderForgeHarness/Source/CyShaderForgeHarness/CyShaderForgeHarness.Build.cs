using UnrealBuildTool;
public class CyShaderForgeHarness : ModuleRules
{
    public CyShaderForgeHarness(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new[] {"Core", "CoreUObject", "Engine", "Projects", "Renderer", "RenderCore", "RHI", "Json", "HeadMountedDisplay"});
        AddEngineThirdPartyPrivateStaticDependencies(Target,"OpenSSL");
        if (Target.Platform == UnrealTargetPlatform.Android)
            AdditionalPropertiesForReceipt.Add("AndroidPlugin", System.IO.Path.Combine(ModuleDirectory, "CyShaderForgeHarness_APL.xml"));
    }
}
