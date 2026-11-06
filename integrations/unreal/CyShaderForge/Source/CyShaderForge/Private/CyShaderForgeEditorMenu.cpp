#include "CyShaderForgeBridge.h"
#include "Components/PrimitiveComponent.h"
#include "Dom/JsonObject.h"
#include "Editor.h"
#include "Engine/World.h"
#include "HAL/PlatformProcess.h"
#include "HAL/FileManager.h"
#include "Interfaces/IPluginManager.h"
#include "LevelEditorViewport.h"
#include "Materials/MaterialInterface.h"
#include "Misc/ConfigCacheIni.h"
#include "Misc/PackageName.h"
#include "Selection.h"
#include "ToolMenus.h"

namespace CyShaderForge
{
    bool WriteJson(const FString&,const TSharedRef<FJsonObject>&);
    static FDelegateHandle MenuStartup;

    static void OpenSceneInCyUI()
    {
        UWorld* World=GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
        if (!World || !FPackageName::DoesPackageExist(World->GetOutermost()->GetName()))
        { UE_LOG(LogTemp,Error,TEXT("CyShaderForge: save this map before preparing its on-disk scene context")); return; }
        FString Tool; GConfig->GetString(TEXT("CyShaderForge"),TEXT("ToolExecutable"),Tool,GEditorPerProjectIni);
        if (Tool.IsEmpty())
        {
            const auto Plugin=IPluginManager::Get().FindPlugin(TEXT("CyShaderForge"));
            Tool=FPaths::ConvertRelativePathToFull(Plugin->GetBaseDir()/TEXT("../../.."))/TEXT("CyShaderForge.exe");
        }
        if (!FPaths::FileExists(Tool)) { UE_LOG(LogTemp,Error,TEXT("CyShaderForge: set [CyShaderForge] ToolExecutable in EditorPerProjectUserSettings.ini to the CyUI application executable")); return; }
        UMaterialInterface* Material=GEditor->GetSelectedObjects()->GetTop<UMaterialInterface>();
        if (!Material)
        for (FSelectionIterator It(*GEditor->GetSelectedActors());It;++It)
        {
            if (auto* Actor=Cast<AActor>(*It))
            {
                TArray<UPrimitiveComponent*> Components; Actor->GetComponents(Components);
                for (auto* Component:Components) if (Component->GetNumMaterials()) { Material=Component->GetMaterial(0); if (Material) break; }
            }
            if (Material) break;
        }
        const FVector Location=GCurrentLevelEditingViewportClient ? GCurrentLevelEditingViewportClient->GetViewLocation() : FVector(180,0,0);
        const FRotator Rotation=GCurrentLevelEditingViewportClient ? GCurrentLevelEditingViewportClient->GetViewRotation() : FRotator(0,180,0);
        auto Vector=[](double A,double B,double C) { return TArray<TSharedPtr<FJsonValue>>{MakeShared<FJsonValueNumber>(A),MakeShared<FJsonValueNumber>(B),MakeShared<FJsonValueNumber>(C)}; };
        auto Plan=MakeShared<FJsonObject>(); Plan->SetNumberField(TEXT("schemaVersion"),1); Plan->SetStringField(TEXT("map"),World->GetOutermost()->GetName());
        Plan->SetStringField(TEXT("material"),Material ? Material->GetOutermost()->GetName() : TEXT("")); Plan->SetNumberField(TEXT("warmup_frames"),4);
        auto Case=MakeShared<FJsonObject>(); Case->SetStringField(TEXT("id"),TEXT("editor-view")); Case->SetNumberField(TEXT("width"),640); Case->SetNumberField(TEXT("height"),360);
        Case->SetArrayField(TEXT("location"),Vector(Location.X,Location.Y,Location.Z)); Case->SetArrayField(TEXT("rotation"),Vector(Rotation.Pitch,Rotation.Yaw,Rotation.Roll)); Case->SetNumberField(TEXT("fov"),60);
        Plan->SetArrayField(TEXT("cases"),{MakeShared<FJsonValueObject>(Case)});
        auto Comparison=MakeShared<FJsonObject>(); Comparison->SetNumberField(TEXT("absolute"),.0001); Comparison->SetNumberField(TEXT("relative"),.0001); Plan->SetObjectField(TEXT("comparison"),Comparison);
        const FString File=FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir()/TEXT("CyShaderForge")/(TEXT("scene-plan-")+FGuid::NewGuid().ToString(EGuidFormats::Digits)+TEXT(".json")));
        IFileManager::Get().MakeDirectory(*FPaths::GetPath(File),true);
        if (!WriteJson(File,Plan)) { UE_LOG(LogTemp,Error,TEXT("CyShaderForge: could not write scene plan")); return; }
        const FString Engine=FPaths::ConvertRelativePathToFull(FPaths::EngineDir()/TEXT("..")),Host=FPaths::ConvertRelativePathToFull(FPaths::GetProjectFilePath());
        const FString Args=FString::Printf(TEXT("--tab 5 --lang fr --unreal-scene-plan \"%s\" --unreal-engine \"%s\" --unreal-host \"%s\""),*File,*Engine,*Host);
        FProcHandle Process=FPlatformProcess::CreateProc(*Tool,*Args,true,false,false,nullptr,0,*FPaths::GetPath(Tool),nullptr);
        if (!Process.IsValid()) { UE_LOG(LogTemp,Error,TEXT("CyShaderForge: could not launch the CyUI application")); }
        else FPlatformProcess::CloseProc(Process);
    }

    void InstallEditorMenu()
    {
        if (IsRunningCommandlet()) return;
        MenuStartup=UToolMenus::RegisterStartupCallback(FSimpleMulticastDelegate::FDelegate::CreateLambda([]
        {
            FToolMenuOwnerScoped Owner(TEXT("CyShaderForge"));
            auto* Menu=UToolMenus::Get()->ExtendMenu(TEXT("LevelEditor.MainMenu.Tools"));
            Menu->FindOrAddSection(TEXT("Programming")).AddMenuEntry(TEXT("CyShaderForgeScene"),
                FText::FromString(TEXT("CyShaderForge — Scene shaders")),
                FText::FromString(TEXT("Open the CyUI shader tool with this saved map, selected material and viewport camera. Captures execute in an isolated worker.")),
                FSlateIcon(),FUIAction(FExecuteAction::CreateStatic(&OpenSceneInCyUI)));
        }));
    }
    void RemoveEditorMenu()
    {
        if (!IsRunningCommandlet()) { UToolMenus::UnRegisterStartupCallback(MenuStartup); UToolMenus::UnregisterOwner(TEXT("CyShaderForge")); }
    }
}
