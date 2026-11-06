using UnrealBuildTool;
public class CyShaderForgeHarness : ModuleRules
{
    public CyShaderForgeHarness(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new[] {"Core", "CoreUObject", "Engine", "Projects", "RenderCore", "RHI", "Json"});
    }
}
