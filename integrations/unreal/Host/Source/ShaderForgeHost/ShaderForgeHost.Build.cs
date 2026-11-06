using UnrealBuildTool;
public class ShaderForgeHost : ModuleRules
{
    public ShaderForgeHost(ReadOnlyTargetRules Target) : base(Target)
    { PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs; PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" }); }
}
