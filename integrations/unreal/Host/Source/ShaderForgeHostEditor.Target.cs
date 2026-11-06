using UnrealBuildTool;
public class ShaderForgeHostEditorTarget : TargetRules
{
    public ShaderForgeHostEditorTarget(TargetInfo Target) : base(Target)
    { Type = TargetType.Editor; DefaultBuildSettings = BuildSettingsVersion.Latest; ExtraModuleNames.Add("ShaderForgeHost"); }
}
