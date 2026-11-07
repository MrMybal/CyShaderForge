#include "CyShaderForgeBridge.h"
#include "AssetCompilingManager.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/MeshComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/Level.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "Interfaces/ITargetPlatform.h"
#include "Interfaces/ITargetPlatformManagerModule.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionCustom.h"
#include "Materials/MaterialFunctionInterface.h"
#include "Materials/MaterialInstance.h"
#include "MaterialShared.h"
#include "Misc/EngineVersion.h"
#include "Misc/Paths.h"
#include "HAL/FileManager.h"
#include "ShaderCompiler.h"
#include "ShaderCore.h"
#include "VertexFactory.h"

namespace CyShaderForge
{
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    FString HashFile(const FString&);

    static TArray<TSharedPtr<FJsonValue>> Strings(const TArray<FString>& Values)
    {
        TArray<TSharedPtr<FJsonValue>> Result;
        for (const FString& Value : Values) Result.Add(MakeShared<FJsonValueString>(Value));
        return Result;
    }

    static TSharedRef<FJsonObject> Parameter(const FMaterialParameterInfo& Info)
    {
        auto Row = MakeShared<FJsonObject>();
        Row->SetStringField(TEXT("name"), Info.Name.ToString());
        Row->SetNumberField(TEXT("association"), int32(Info.Association));
        Row->SetNumberField(TEXT("index"), Info.Index);
        return Row;
    }

    static TSharedRef<FJsonObject> MaterialAudit(UMaterialInterface* Asset)
    {
        auto Row = MakeShared<FJsonObject>();
        UMaterial* Base = Asset->GetMaterial();
        Row->SetStringField(TEXT("object"), Asset->GetPathName());
        Row->SetStringField(TEXT("master"), Base->GetPathName());
        Row->SetNumberField(TEXT("blend_mode"), int32(Asset->GetBlendMode()));
        Row->SetNumberField(TEXT("domain"), int32(Base->MaterialDomain));
        Row->SetBoolField(TEXT("two_sided"), Asset->IsTwoSided());
        Row->SetBoolField(TEXT("master_fully_rough"), Base->bFullyRough);
        TArray<FString> Chain;
        for (UMaterialInterface* Current = Asset; Current && !Chain.Contains(Current->GetPathName()); )
        {
            Chain.Add(Current->GetPathName());
            auto* Instance = Cast<UMaterialInstance>(Current);
            Current = Instance ? Instance->Parent.Get() : nullptr;
        }
        Row->SetArrayField(TEXT("parent_chain"), Strings(Chain));
        TArray<TSharedPtr<FJsonValue>> Scalars, Vectors, Textures, Switches;
        TArray<FMaterialParameterInfo> Infos; TArray<FGuid> Ids;
        Asset->GetAllScalarParameterInfo(Infos, Ids);
        for (const auto& Info : Infos)
        {
            float Value;
            if (Asset->GetScalarParameterValue(Info, Value))
            { auto Item = Parameter(Info); Item->SetNumberField(TEXT("value"), Value); Scalars.Add(MakeShared<FJsonValueObject>(Item)); }
        }
        Infos.Reset(); Ids.Reset(); Asset->GetAllVectorParameterInfo(Infos, Ids);
        for (const auto& Info : Infos)
        {
            FLinearColor Value;
            if (Asset->GetVectorParameterValue(Info, Value))
            {
                auto Item = Parameter(Info); TArray<TSharedPtr<FJsonValue>> Channels;
                for (float Channel : {Value.R, Value.G, Value.B, Value.A}) Channels.Add(MakeShared<FJsonValueNumber>(Channel));
                Item->SetArrayField(TEXT("value"), Channels); Vectors.Add(MakeShared<FJsonValueObject>(Item));
            }
        }
        Infos.Reset(); Ids.Reset(); Asset->GetAllTextureParameterInfo(Infos, Ids);
        for (const auto& Info : Infos)
        {
            UTexture* Value = nullptr;
            if (Asset->GetTextureParameterValue(Info, Value))
            { auto Item = Parameter(Info); Item->SetStringField(TEXT("value"), Value ? Value->GetPathName() : TEXT("")); Textures.Add(MakeShared<FJsonValueObject>(Item)); }
        }
        Infos.Reset(); Ids.Reset(); Asset->GetAllStaticSwitchParameterInfo(Infos, Ids);
        for (const auto& Info : Infos)
        {
            bool Value; FGuid Id;
            if (Asset->GetStaticSwitchParameterValue(Info, Value, Id))
            { auto Item = Parameter(Info); Item->SetBoolField(TEXT("value"), Value); Switches.Add(MakeShared<FJsonValueObject>(Item)); }
        }
        Row->SetArrayField(TEXT("scalar_parameters"), Scalars); Row->SetArrayField(TEXT("vector_parameters"), Vectors);
        Row->SetArrayField(TEXT("texture_parameters"), Textures); Row->SetArrayField(TEXT("static_switches"), Switches);
        TArray<UMaterialFunctionInterface*> Functions; Base->GetDependentFunctions(Functions);
        TArray<FString> FunctionNames; TArray<TSharedPtr<FJsonValue>> Custom;
        auto Expressions = [&Custom](TConstArrayView<TObjectPtr<UMaterialExpression>> Items)
        {
            for (UMaterialExpression* Expression : Items)
                if (auto* Node = Cast<UMaterialExpressionCustom>(Expression))
                {
                    auto Item = MakeShared<FJsonObject>(); Item->SetStringField(TEXT("object"), Node->GetPathName());
                    Item->SetStringField(TEXT("description"), Node->Description); Item->SetStringField(TEXT("code"), Node->Code);
                    Item->SetArrayField(TEXT("includes"), Strings(Node->IncludeFilePaths)); Custom.Add(MakeShared<FJsonValueObject>(Item));
                }
        };
        Expressions(Base->GetExpressions());
        for (auto* Function : Functions) { FunctionNames.AddUnique(Function->GetPathName()); Expressions(Function->GetExpressions()); }
        Row->SetArrayField(TEXT("functions"), Strings(FunctionNames)); Row->SetArrayField(TEXT("custom_expressions"), Custom);
        return Row;
    }

    bool InspectAssets(const FString& PlanFile, const FString& Destination, FString& Error)
    {
        auto Plan = ReadJson(PlanFile);
        if (!Plan || Plan->GetIntegerField(TEXT("schemaVersion")) != 1) { Error = TEXT("Asset audit requires a v1 JSON plan"); return false; }
        IFileManager::Get().MakeDirectory(*Destination, true);
        auto Report = MakeShared<FJsonObject>(); Report->SetNumberField(TEXT("schemaVersion"), 1);
        Report->SetStringField(TEXT("kind"), TEXT("CyShaderForge.UnrealAssetAudit"));
        Report->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
        Report->SetStringField(TEXT("plan_sha256"), HashFile(PlanFile));
        Report->SetBoolField(TEXT("outputs_validated"), false); Report->SetBoolField(TEXT("benchmarked"), false);
        TArray<TSharedPtr<FJsonValue>> Assets, Maps, Materials, Errors;
        TSet<FString> SeenMaterials;
        auto AddMaterial = [&](UMaterialInterface* Material)
        {
            if (Material && !SeenMaterials.Contains(Material->GetPathName()))
            { SeenMaterials.Add(Material->GetPathName()); Materials.Add(MakeShared<FJsonValueObject>(MaterialAudit(Material))); }
        };
        const TArray<TSharedPtr<FJsonValue>>* Requested = nullptr;
        if (Plan->TryGetArrayField(TEXT("assets"), Requested))
        {
            if (Requested->Num() > 512) { Error = TEXT("Limit each asset audit to 512 objects"); return false; }
            for (const auto& Value : *Requested)
            {
                const FString Path = Value->AsString(); UObject* Asset = LoadObject<UObject>(nullptr, *Path);
                if (!Asset) { Errors.Add(MakeShared<FJsonValueString>(TEXT("Could not load ") + Path)); continue; }
                auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("object"), Asset->GetPathName());
                Row->SetStringField(TEXT("class"), Asset->GetClass()->GetPathName());
                TArray<TSharedPtr<FJsonValue>> Slots;
                auto AddSlot = [&](const FName& Name, UMaterialInterface* Material)
                {
                    auto Slot = MakeShared<FJsonObject>(); Slot->SetStringField(TEXT("name"), Name.ToString());
                    Slot->SetStringField(TEXT("material"), Material ? Material->GetPathName() : TEXT(""));
                    Slots.Add(MakeShared<FJsonValueObject>(Slot)); AddMaterial(Material);
                };
                if (auto* Mesh = Cast<USkeletalMesh>(Asset))
                    for (const auto& Slot : Mesh->GetMaterials()) AddSlot(Slot.MaterialSlotName, Slot.MaterialInterface);
                if (auto* Mesh = Cast<UStaticMesh>(Asset))
                    for (const auto& Slot : Mesh->GetStaticMaterials()) AddSlot(Slot.MaterialSlotName, Slot.MaterialInterface);
                AddMaterial(Cast<UMaterialInterface>(Asset)); Row->SetArrayField(TEXT("material_slots"), Slots);
                Assets.Add(MakeShared<FJsonValueObject>(Row));
            }
        }
        if (Plan->TryGetArrayField(TEXT("maps"), Requested))
        {
            if (Requested->Num() > 32) { Error = TEXT("Limit each placed-actor audit to 32 saved worlds"); return false; }
            for (const auto& Value : *Requested)
            {
                const FString Path = Value->AsString(); UWorld* World = LoadObject<UWorld>(nullptr, *Path);
                if (!World) { Errors.Add(MakeShared<FJsonValueString>(TEXT("Could not load map ") + Path)); continue; }
                auto Map = MakeShared<FJsonObject>(); Map->SetStringField(TEXT("object"), World->GetPathName());
                Map->SetStringField(TEXT("requested_object"), Path);
                TArray<TSharedPtr<FJsonValue>> Components;
                // LoadObject does not initialize UWorld's runtime Levels array. The
                // serialized persistent level still owns the placed actors.
                TArray<ULevel*> Levels = World->GetLevels();
                if (World->PersistentLevel) Levels.AddUnique(World->PersistentLevel);
                int32 ActorCount = 0;
                for (ULevel* Level : Levels) if (Level)
                    for (AActor* Actor : Level->Actors) if (Actor)
                    {
                        ++ActorCount;
                        TInlineComponentArray<UMeshComponent*> Meshes(Actor);
                        for (auto* Component : Meshes)
                        {
                            auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("actor"), Actor->GetPathName());
                            Row->SetStringField(TEXT("actor_class"), Actor->GetClass()->GetPathName());
                            Row->SetStringField(TEXT("component"), Component->GetName());
                            Row->SetStringField(TEXT("component_class"), Component->GetClass()->GetName());
                            Row->SetNumberField(TEXT("instances"), Cast<UInstancedStaticMeshComponent>(Component) ? CastChecked<UInstancedStaticMeshComponent>(Component)->GetInstanceCount() : 1);
                            UObject* Mesh = nullptr;
                            if (auto* Static = Cast<UStaticMeshComponent>(Component)) Mesh = Static->GetStaticMesh();
                            if (auto* Skeletal = Cast<USkeletalMeshComponent>(Component)) Mesh = Skeletal->GetSkeletalMeshAsset();
                            Row->SetStringField(TEXT("mesh"), Mesh ? Mesh->GetPathName() : TEXT(""));
                            TArray<FString> Slots;
                            for (int32 Index = 0; Index < Component->GetNumMaterials(); ++Index)
                            { auto* Material = Component->GetMaterial(Index); Slots.Add(Material ? Material->GetPathName() : TEXT("")); AddMaterial(Material); }
                            Row->SetArrayField(TEXT("materials"), Strings(Slots)); Components.Add(MakeShared<FJsonValueObject>(Row));
                        }
                    }
                Map->SetArrayField(TEXT("mesh_components"), Components);
                Map->SetNumberField(TEXT("serialized_actors"), ActorCount);
                Map->SetNumberField(TEXT("loaded_levels"), Levels.Num());
                Map->SetStringField(TEXT("scope"), TEXT("Serialized actors in loaded levels; excludes BeginPlay spawns, unloaded streaming/partition cells and runtime material changes"));
                Maps.Add(MakeShared<FJsonValueObject>(Map));
                Report->SetArrayField(TEXT("maps"), Maps); Report->SetArrayField(TEXT("materials"), Materials);
                WriteJson(Destination / TEXT("asset-audit.partial.json"), Report);
            }
        }
        Report->SetArrayField(TEXT("assets"), Assets); Report->SetArrayField(TEXT("maps"), Maps);
        Report->SetArrayField(TEXT("materials"), Materials); Report->SetArrayField(TEXT("errors"), Errors);
        Report->SetBoolField(TEXT("complete"), Errors.IsEmpty());
        if (!WriteJson(Destination / TEXT("asset-audit.json"), Report)) { Error = TEXT("Could not save asset audit"); return false; }
        return true;
    }

    bool CaptureMaterialTarget(const FString& PlanFile, const FString& Destination, FString& Error)
    {
        auto Plan = ReadJson(PlanFile);
        if (!Plan || Plan->GetIntegerField(TEXT("schemaVersion")) != 1) { Error = TEXT("Target material capture requires a v1 JSON plan"); return false; }
        auto* Target = GetTargetPlatformManagerRef().FindTargetPlatform(Plan->GetStringField(TEXT("target_platform")));
        const FName Format(*Plan->GetStringField(TEXT("shader_format")));
        TArray<FName> Formats; if (Target) Target->GetAllTargetedShaderFormats(Formats);
        if (!Target || !Formats.Contains(Format)) { Error = TEXT("Shader format is not enabled by the project's target platform configuration"); return false; }
        if (!HasEngineHooks()) { Error = TEXT("Target capture needs the source-engine compiler hooks"); return false; }
        const EShaderPlatform Platform = ShaderFormatToLegacyShaderPlatform(Format);
        const auto& Objects = Plan->GetArrayField(TEXT("materials"));
        if (Objects.IsEmpty() || Objects.Num() > 64) { Error = TEXT("Select 1 to 64 material interfaces"); return false; }
        IFileManager::Get().MakeDirectory(*Destination, true);
        auto Report = MakeShared<FJsonObject>(); Report->SetNumberField(TEXT("schemaVersion"), 1);
        Report->SetStringField(TEXT("engine_version"), FEngineVersion::Current().ToString());
        Report->SetStringField(TEXT("target_platform"), Target->PlatformName()); Report->SetStringField(TEXT("shader_format"), Format.ToString());
        Report->SetStringField(TEXT("plan_sha256"), HashFile(PlanFile));
        Report->SetBoolField(TEXT("outputs_validated"), false); Report->SetBoolField(TEXT("benchmarked"), false);
        TArray<TSharedPtr<FJsonValue>> Materials; bool Success = true;
        for (const auto& Value : Objects)
        {
            auto* Asset = LoadObject<UMaterialInterface>(nullptr, *Value->AsString());
            if (!Asset) { Error = TEXT("Target material could not be loaded: ") + Value->AsString(); return false; }
            auto Row = MaterialAudit(Asset);
            UMaterialInterface* Owner = Asset;
            while (auto* Instance = Cast<UMaterialInstance>(Owner))
            {
                if (Instance->bHasStaticPermutationResource || !Instance->Parent) break;
                Owner = Instance->Parent;
            }
            Row->SetStringField(TEXT("compiled_owner"), Owner->GetPathName());
            TMap<FString, TArray<TRefCountPtr<FMaterialShaderMap>>> ShaderMaps;
            {
                FMaterialUpdateContext Context(FMaterialUpdateContext::EOptions::Default, Platform);
                Context.AddMaterialInterface(Asset);
                UMaterial::CompileMaterialsForRemoteRecompile({Owner}, Platform, Target, ShaderMaps);
                FAssetCompilingManager::Get().FinishAllCompilation(); GShaderCompilingManager->FinishAllCompilation();
            }
            TArray<TSharedPtr<FJsonValue>> Results;
            const auto* MapsForOwner = ShaderMaps.Find(Owner->GetPathName());
            if (!MapsForOwner || MapsForOwner->IsEmpty()) Success = false;
            if (MapsForOwner) for (const auto& Map : *MapsForOwner)
            {
                auto Item = MakeShared<FJsonObject>();
                Item->SetBoolField(TEXT("compiled"), Map && Map->CompiledSuccessfully());
                Success &= Map && Map->CompiledSuccessfully();
                if (Map)
                {
                    Item->SetNumberField(TEXT("quality_level"), int32(Map->GetShaderMapId().QualityLevel));
                    // Match the compiler capture's group without conflating instances
                    // that have different static permutations or Material quality.
                    // NullRHI commandlets need not have a cached SM5 resource.
                    FMaterialResource IdentityResource;
                    IdentityResource.SetMaterial(Owner->GetMaterial(), Cast<UMaterialInstance>(Owner),
                        GetMaxSupportedFeatureLevel(Platform), Map->GetShaderMapId().QualityLevel);
                    Item->SetStringField(TEXT("capture_group"), IdentityResource.GetUniqueAssetName(Platform, Map->GetShaderMapId()));
                    TMap<FShaderId, TShaderRef<FShader>> Shaders; Map->GetShaderList(Shaders);
                    TArray<TSharedPtr<FJsonValue>> Jobs;
                    for (const auto& Pair : Shaders)
                    {
                        auto Job = MakeShared<FJsonObject>(); auto Shader = Pair.Value;
                        Job->SetStringField(TEXT("type"), Pair.Key.Type->GetName());
                        Job->SetStringField(TEXT("vertex_factory"), Pair.Key.VFType ? Pair.Key.VFType->GetName() : TEXT(""));
                        Job->SetNumberField(TEXT("permutation"), Pair.Key.PermutationId);
                        Job->SetNumberField(TEXT("instructions"), Shader->GetNumInstructions());
                        Job->SetNumberField(TEXT("texture_samplers"), Shader->GetNumTextureSamplers());
                        Jobs.Add(MakeShared<FJsonValueObject>(Job));
                    }
                    Item->SetArrayField(TEXT("shaders"), Jobs);
                }
                Results.Add(MakeShared<FJsonValueObject>(Item));
            }
            Row->SetArrayField(TEXT("resources"), Results); Materials.Add(MakeShared<FJsonValueObject>(Row));
            Report->SetArrayField(TEXT("materials"), Materials); Report->SetBoolField(TEXT("compiled"), Success);
            WriteJson(Destination / TEXT("material-target-capture.json"), Report);
        }
        if (!Success) Error = TEXT("One or more target materials failed compilation; inspect retained report");
        return Success;
    }
}
