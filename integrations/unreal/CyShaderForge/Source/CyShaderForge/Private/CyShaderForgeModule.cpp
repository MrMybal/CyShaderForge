#include "CyShaderForgeBridge.h"
#include "Interfaces/IPluginManager.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "ShaderCore.h"
namespace CyShaderForge { void InstallEditorMenu(); void RemoveEditorMenu(); }

class FCyShaderForgeModule : public IModuleInterface
{
public:
    void StartupModule() override
    {
        const auto Plugin = IPluginManager::Get().FindPlugin(TEXT("CyShaderForge"));
        check(Plugin.IsValid());
        AddShaderSourceDirectoryMapping(TEXT("/Plugin/CyShaderForge"), FPaths::Combine(Plugin->GetBaseDir(), TEXT("Shaders")));
        CyShaderForge::InstallHooks();
        CyShaderForge::InstallEditorMenu();
    }
    void ShutdownModule() override { CyShaderForge::RemoveEditorMenu(); CyShaderForge::RemoveHooks(); }
};
IMPLEMENT_MODULE(FCyShaderForgeModule, CyShaderForge)
