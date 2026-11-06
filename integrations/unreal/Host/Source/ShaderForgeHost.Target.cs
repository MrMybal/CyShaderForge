using UnrealBuildTool;
public class ShaderForgeHostTarget : TargetRules
{
    public ShaderForgeHostTarget(TargetInfo Target) : base(Target)
    { Type = TargetType.Game; DefaultBuildSettings = BuildSettingsVersion.Latest; ExtraModuleNames.Add("ShaderForgeHost"); }
}
