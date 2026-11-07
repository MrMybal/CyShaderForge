#include "CyShaderForgeBridge.h"
#include "CyShaderForgeCompat.h"
#include "CyShaderForgeSceneProvider.h"
#include "AssetCompilingManager.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/StaticMeshComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Dom/JsonObject.h"
#include "DynamicRHI.h"
#include "Editor.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/DirectionalLight.h"
#include "Engine/PostProcessVolume.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "FileHelpers.h"
#include "Framework/Application/SlateApplication.h"
#include "Interfaces/ISlateRHIRendererModule.h"
#include "GlobalShader.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "Interfaces/IPluginManager.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionMultiply.h"
#include "Materials/MaterialExpressionVectorParameter.h"
#include "Materials/MaterialExpressionTextureSampleParameter2D.h"
#include "Materials/MaterialExpressionSceneTexture.h"
#include "Materials/MaterialExpressionComponentMask.h"
#include "Materials/MaterialExpressionTextureCoordinate.h"
#include "Materials/MaterialExpressionVertexInterpolator.h"
#include "MaterialShaderPrecompileMode.h"
#include "MaterialShared.h"
#include "MaterialDomain.h"
#include "Misc/EngineVersion.h"
#include "Misc/App.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/ScopeExit.h"
#include "RenderingThread.h"
#include "SceneInterface.h"
#include "ShaderCompiler.h"
#include "StaticMeshResources.h"
#include "Slate/WidgetRenderer.h"
#include "Widgets/Images/SImage.h"
#include "UObject/SavePackage.h"
#include "UObject/StrongObjectPtr.h"
#include "VertexFactory.h"

namespace CyShaderForge
{
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    FString HashFile(const FString&);
    static TMap<FName,FSceneShaderResolver> SceneResolvers;
    bool RegisterSceneShaderResolver(FName Id,FSceneShaderResolver Resolver)
    {
        check(IsInGameThread());
        if (Id.IsNone() || !Resolver.IsBound() || SceneResolvers.Contains(Id)) return false;
        SceneResolvers.Add(Id,MoveTemp(Resolver)); return true;
    }
    void UnregisterSceneShaderResolver(FName Id) { check(IsInGameThread()); SceneResolvers.Remove(Id); }

    static TSharedRef<FJsonObject> ConfigHashes(const FString& Root)
    {
        auto Result=MakeShared<FJsonObject>(); TArray<FString> Files;
        IFileManager::Get().FindFilesRecursive(Files,*Root,TEXT("*.ini"),true,false);
        for (const FString& File:Files) { FString Relative=File; FPaths::MakePathRelativeTo(Relative,*(Root+TEXT("/"))); Result->SetStringField(Relative,HashFile(File)); }
        return Result;
    }
    static TSharedRef<FJsonObject> SceneEnvironment()
    {
        auto Result=MakeShared<FJsonObject>(); Result->SetStringField(TEXT("project_sha256"),HashFile(FPaths::GetProjectFilePath()));
        Result->SetObjectField(TEXT("project_config"),ConfigHashes(FPaths::ProjectConfigDir()));
        Result->SetObjectField(TEXT("engine_config"),ConfigHashes(FPaths::EngineConfigDir()));
        auto Plugins=MakeShared<FJsonObject>();
        for (const auto& Plugin:IPluginManager::Get().GetEnabledPlugins()) Plugins->SetObjectField(Plugin->GetName(),ConfigHashes(Plugin->GetBaseDir()/TEXT("Config")));
        Result->SetObjectField(TEXT("plugin_config"),Plugins);
        auto Modules=MakeShared<FJsonObject>(); TArray<FModuleStatus> Status; FModuleManager::Get().QueryModules(Status);
        FString Engine=FPaths::ConvertRelativePathToFull(FPaths::EngineDir()); FPaths::NormalizeDirectoryName(Engine);
        for (const auto& Module:Status)
        {
            FString File=FPaths::ConvertRelativePathToFull(Module.FilePath); FPaths::NormalizeFilename(File);
            if (Module.bIsLoaded && !File.StartsWith(Engine+TEXT("/"))) Modules->SetStringField(Module.Name,HashFile(File));
        }
        for (const FString& Name:TArray<FString>{TEXT("Renderer"),TEXT("RenderCore"),TEXT("RHI"),TEXT("D3D12RHI"),TEXT("VulkanRHI")})
        {
            if (!FModuleManager::Get().IsModuleLoaded(FName(*Name))) continue;
            const FString File=FModuleManager::Get().GetModuleFilename(FName(*Name));
            if (IFileManager::Get().FileExists(*File)) Modules->SetStringField(Name,HashFile(File));
        }
        Result->SetObjectField(TEXT("modules"),Modules);
        auto CVars=MakeShared<FJsonObject>();
        for (const FString& Name:TArray<FString>{TEXT("r.Nanite"),TEXT("r.RayTracing"),TEXT("r.ForwardShading"),TEXT("r.AllowStaticLighting"),TEXT("r.Shadow.Virtual.Enable"),TEXT("r.DynamicGlobalIlluminationMethod"),TEXT("r.ReflectionMethod"),TEXT("r.AntiAliasingMethod"),TEXT("r.MaterialQualityLevel"),TEXT("r.ScreenPercentage"),TEXT("r.TextureStreaming"),TEXT("r.MipMapLODBias"),TEXT("r.UsePreExposure"),TEXT("r.SceneColorFormat"),TEXT("r.SeparateTranslucency")})
            if (const auto* CVar=IConsoleManager::Get().FindConsoleVariable(*Name)) CVars->SetStringField(Name,CVar->GetString());
        Result->SetObjectField(TEXT("render_cvars"),CVars);
        return Result;
    }
    static bool SameHashObject(const TSharedPtr<FJsonObject>& A,const TSharedPtr<FJsonObject>& B)
    {
        if (A->Values.Num()!=B->Values.Num()) return false;
        for (const auto& Pair:A->Values)
        {
            if (!B->HasField(Pair.Key)) return false;
            if (Pair.Value->Type==EJson::Object) { if (!SameHashObject(Pair.Value->AsObject(),B->GetObjectField(Pair.Key))) return false; }
            else if (Pair.Value->AsString()!=B->GetStringField(Pair.Key)) return false;
        }
        return true;
    }

    static TArray<TSharedPtr<FJsonValue>> Numbers(std::initializer_list<double> Values)
    {
        TArray<TSharedPtr<FJsonValue>> Result;
        for (double Value : Values) Result.Add(MakeShared<FJsonValueNumber>(Value));
        return Result;
    }

    static bool SaveAsset(UObject* Object, const FString& File, FString& Error)
    {
        IFileManager::Get().MakeDirectory(*FPaths::GetPath(File), true);
        FSavePackageArgs Args; Args.TopLevelFlags = RF_Public | RF_Standalone; Args.SaveFlags = SAVE_NoError;
        if (!UPackage::SavePackage(Object->GetPackage(), Object, *File, Args)) { Error = TEXT("Could not save scene fixture asset"); return false; }
        return true;
    }

    static FString PipelineName(const FHashedName& Name)
    {
        for (auto* Link=FShaderPipelineType::GetTypeList();Link;Link=Link->Next())
            if ((**Link)->GetHashedName()==Name) return (**Link)->GetName();
        return FString();
    }

    // Resolve by the complete shader id, including permutation and vertex factory. A name alone is ambiguous.
    static TShaderRef<FShader> ResolveSceneShader(const TSharedPtr<FJsonObject>& Selection, UMaterialInterface* Material,const TSharedPtr<FJsonObject>& Scene=nullptr)
    {
        if (Scene)
        {
            FString Provider;
            if (Scene->TryGetStringField(TEXT("shader_provider"),Provider) && !Provider.IsEmpty())
            {
                const auto* Resolver=SceneResolvers.Find(FName(*Provider)); TShaderRef<FShader> Result; FString Error;
                if (Resolver && Resolver->Execute(*Selection,*Scene,Result,Error)) return Result;
                UE_LOG(LogTemp,Error,TEXT("CyShaderForge scene provider %s unavailable or rejected selection: %s"),*Provider,*Error);
                return {};
            }
        }
        FShaderType* Type = FShaderType::GetShaderTypeByName(*Selection->GetStringField(TEXT("shader_type")));
        if (!Type) return {};
        const int32 Permutation = Selection->GetIntegerField(TEXT("permutation_id"));
        if (Type->GetGlobalShaderType()) return GetGlobalShaderMap(GMaxRHIFeatureLevel)->GetShader(Type, Permutation);
        if (!Material) return {};
        const FMaterialResource* Resource = ActiveMaterialResource(Material);
        const FMaterialShaderMap* Map = nullptr;
        if (Resource)
        {
            ENQUEUE_RENDER_COMMAND(CysfResolveSceneMap)([Resource,&Map](FRHICommandListImmediate&) { Map=Resource->GetRenderingThreadShaderMap(); });
            FlushRenderingCommands();
        }
        if (!Map) return {};
        TMap<FShaderId,TShaderRef<FShader>> Shaders; Map->GetShaderList(Shaders);
        FString VF,Pipeline; Selection->TryGetStringField(TEXT("vertex_factory"), VF); Selection->TryGetStringField(TEXT("shader_pipeline"),Pipeline);
        for (const auto& Pair : Shaders)
        {
            const auto& Ref = Pair.Value;
            const FVertexFactoryType* Factory = Ref->GetVertexFactoryType(Ref.GetShaderMap()->GetPointerTable());
            if (Ref.GetType() == Type && Pair.Key.PermutationId == Permutation && (Factory ? FString(Factory->GetName()) : FString()) == VF && PipelineName(Pair.Key.ShaderPipelineName)==Pipeline) return Ref;
        }
        return {};
    }

    static bool SnapshotScenePackages(const FString& Map, const FString& Material, const FString& Destination,
        TArray<TSharedPtr<FJsonValue>>& Assets, FString& Error,const TArray<TSharedPtr<FJsonValue>>* Additional=nullptr,
        TArray<TSharedPtr<FJsonValue>>* MissingSoft=nullptr)
    {
        auto& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>(TEXT("AssetRegistry")).Get();
        Registry.SearchAllAssets(true);
        TArray<TPair<FName,bool>> Pending{{FName(*Map),true},{FName(*Material),true}}; TSet<FName> Seen,Missing;
        if (Additional) for (const auto& Value:*Additional) Pending.Add({FName(*Value->AsString()),true});
        uint64 Bytes = 0;
        while (Pending.Num())
        {
            const auto Entry=Pending.Pop(); const FName Package=Entry.Key;
            if (Package.IsNone() || Seen.Contains(Package) || Package.ToString().StartsWith(TEXT("/Script/"))) continue;
            FString File;
            if (!FPackageName::DoesPackageExist(Package.ToString(), &File))
            {
                if (Entry.Value || !MissingSoft) { Error=TEXT("Required scene dependency has no on-disk package: ")+Package.ToString(); return false; }
                if (!Missing.Contains(Package))
                {
                    if (Missing.Num()>=128) { Error=TEXT("Scene has more than 128 unresolved soft dependencies"); return false; }
                    Missing.Add(Package); MissingSoft->Add(MakeShared<FJsonValueString>(Package.ToString()));
                }
                continue;
            }
            Seen.Add(Package);
            TArray<FAssetDependency> Dependencies; Registry.GetDependencies(FAssetIdentifier(Package),Dependencies,UE::AssetRegistry::EDependencyCategory::Package);
            for (const auto& Dependency:Dependencies) Pending.Add({Dependency.AssetId.PackageName,EnumHasAnyFlags(Dependency.Properties,UE::AssetRegistry::EDependencyProperty::Hard)});
            for (const FString& Ext : TArray<FString>{FPaths::GetExtension(File,true),TEXT(".uexp"),TEXT(".ubulk"),TEXT(".uptnl")})
            {
                const FString Source = FPaths::ChangeExtension(File,Ext);
                if (!IFileManager::Get().FileExists(*Source)) continue;
                const int64 Size = IFileManager::Get().FileSize(*Source);
                Bytes += Size;
                if (Bytes > 1024ull*1024*1024 || Assets.Num() >= 512) { Error = TEXT("Scene package snapshot exceeds its 1 GiB / 512 file limit"); return false; }
                const FString Relative = TEXT("assets") / Package.ToString().RightChop(1) + Ext;
                IFileManager::Get().MakeDirectory(*FPaths::GetPath(Destination/Relative),true);
                if (IFileManager::Get().Copy(*(Destination/Relative),*Source) != COPY_OK) { Error = TEXT("Could not snapshot scene dependency"); return false; }
                auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("package"),Package.ToString());
                Row->SetStringField(TEXT("extension"),Ext); Row->SetStringField(TEXT("file"),Relative); Row->SetStringField(TEXT("sha256"),HashFile(Source));
                Assets.Add(MakeShared<FJsonValueObject>(Row));
            }
        }
        return true;
    }

    bool SceneFixture(const FString& Destination, FString& Error, const FString& Kind)
    {
        if (!GEditor || !GDynamicRHI || GUsingNullRHI || IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Scene fixture requires rendering and a new directory"); return false; }
        IFileManager::Get().MakeDirectory(*Destination,true);
        if (auto* CVar = IConsoleManager::Get().FindConsoleVariable(TEXT("r.DumpShaderDebugInfo"))) CVar->Set(1,ECVF_SetByCode);
        const bool bPostProcessUV=Kind==TEXT("post_process_uv"),bPostProcess=Kind==TEXT("post_process") || bPostProcessUV,bLit=Kind==TEXT("lit");
        if (Kind!=TEXT("surface") && !bPostProcess && !bLit) { Error=TEXT("Unknown scene fixture kind"); return false; }
        UMaterial* Background=nullptr;
        if (bPostProcess)
        {
            Background=LoadObject<UMaterial>(nullptr,TEXT("/Game/CysfScene/M_Surface"));
            if (!Background)
            {
                if (!SceneFixture(Destination/TEXT("surface-seed"),Error,TEXT("surface"))) return false;
                Background=LoadObject<UMaterial>(nullptr,TEXT("/Game/CysfScene/M_Surface"));
            }
        }
        const FString ObjectName=bPostProcessUV ? TEXT("M_PostProcess_UV") : bPostProcess ? TEXT("M_PostProcess_RGB") : bLit ? TEXT("M_Lit") : TEXT("M_Surface");
        const FString Asset=TEXT("/Game/CysfScene/")+ObjectName,MapName=bPostProcessUV ? TEXT("/Game/CysfScene/ScenePostProcessUV") : bPostProcess ? TEXT("/Game/CysfScene/ScenePostProcessRGB") : bLit ? TEXT("/Game/CysfScene/SceneLit") : TEXT("/Game/CysfScene/Scene");
        UMaterial* Material = LoadObject<UMaterial>(nullptr,*Asset);
        const bool bNewMaterial=Material==nullptr;
        if (!Material)
        {
            Material = NewObject<UMaterial>(CreatePackage(*Asset),*ObjectName,RF_Public|RF_Standalone);
            Material->SetShadingModel(bLit ? MSM_DefaultLit : MSM_Unlit); Material->TwoSided = true;
            if (bPostProcess) { Material->MaterialDomain=MD_PostProcess; Material->BlendableLocation=BL_SceneColorBeforeDOF; }
            auto* Color = NewObject<UMaterialExpressionVectorParameter>(Material); Color->ParameterName = TEXT("SurfaceColor"); Color->DefaultValue = FLinearColor(.25f,.5f,.75f);
            UMaterialExpression* Input=nullptr;
            if (bPostProcess)
            {
                auto* SceneTexture=NewObject<UMaterialExpressionSceneTexture>(Material); SceneTexture->SceneTextureId=PPI_PostProcessInput0;
                if (bPostProcessUV)
                {
                    auto* UV=NewObject<UMaterialExpressionTextureCoordinate>(Material);
                    auto* Interpolator=NewObject<UMaterialExpressionVertexInterpolator>(Material);Interpolator->Input.Connect(0,UV);
                    SceneTexture->Coordinates.Connect(0,Interpolator);
                    Material->GetExpressionCollection().AddExpression(UV);Material->GetExpressionCollection().AddExpression(Interpolator);
                }
                auto* RGB=NewObject<UMaterialExpressionComponentMask>(Material); RGB->R=true; RGB->G=true; RGB->B=true; RGB->A=false; RGB->Input.Connect(0,SceneTexture);
                Material->GetExpressionCollection().AddExpression(SceneTexture); Input=RGB;
            }
            else
            {
                auto* Sample = NewObject<UMaterialExpressionTextureSampleParameter2D>(Material); Sample->ParameterName=TEXT("SurfaceTexture");
                Sample->Texture = LoadObject<UTexture>(nullptr,TEXT("/Engine/EngineResources/DefaultTexture.DefaultTexture")); Sample->SamplerType=SAMPLERTYPE_Color; Input=Sample;
            }
            auto* Product = NewObject<UMaterialExpressionMultiply>(Material); Product->A.Connect(0,Color); Product->B.Connect(0,Input);
            for (UMaterialExpression* Expression : TArray<UMaterialExpression*>{Color,Input,Product}) Material->GetExpressionCollection().AddExpression(Expression);
            if (bLit) Material->GetEditorOnlyData()->BaseColor.Connect(0,Product);
            else Material->GetEditorOnlyData()->EmissiveColor.Connect(0,Product);
        }
        const FDateTime Started = FDateTime::UtcNow();
        Material->PostEditChange(); Material->ForceRecompileForRendering(EMaterialShaderPrecompileMode::Synchronous);
        FAssetCompilingManager::Get().FinishAllCompilation(); GShaderCompilingManager->FinishAllCompilation(); FlushRenderingCommands();
        const auto* CompiledResource=ActiveMaterialResource(Material);
        if (!CompiledResource || !CompiledResource->GetGameThreadShaderMap() || !CompiledResource->GetGameThreadShaderMap()->CompiledSuccessfully())
        { Error=TEXT("Fixture material compilation failed; no default-material fallback, save or validation is allowed"); return false; }
        if (bNewMaterial && !SaveAsset(Material,FPackageName::LongPackageNameToFilename(Asset,FPackageName::GetAssetPackageExtension()),Error)) return false;
        FString ExistingMap; const bool bNewMap=!FPackageName::DoesPackageExist(MapName,&ExistingMap);
        UWorld* World = bNewMap ? GEditor->NewMap() : UEditorLoadingAndSavingUtils::LoadMap(ExistingMap);
        if (!World) { Error=TEXT("Could not create fixture world"); return false; }
        if (bNewMap)
        {
        auto* Actor = World->SpawnActor<AStaticMeshActor>();
        Actor->GetStaticMeshComponent()->SetStaticMesh(LoadObject<UStaticMesh>(nullptr,TEXT("/Engine/BasicShapes/Sphere.Sphere")));
        Actor->GetStaticMeshComponent()->SetMaterial(0,bPostProcess ? Background : Material); Actor->SetActorLocation(FVector::ZeroVector);
        if (bPostProcess)
        {
            auto* Volume=World->SpawnActor<APostProcessVolume>(); Volume->bUnbound=true;
            Volume->Settings.WeightedBlendables.Array.Add(FWeightedBlendable(1.f,Material));
        }
        if (bLit)
        {
            auto* Light=World->SpawnActor<ADirectionalLight>(); Light->SetActorRotation(FRotator(-35,-135,0));
            Light->GetLightComponent()->SetMobility(EComponentMobility::Movable); Light->GetLightComponent()->SetIntensity(3.f); Light->GetLightComponent()->SetCastShadows(false);
        }
        if (!UEditorLoadingAndSavingUtils::SaveMap(World,MapName)) { Error=TEXT("Could not save fixture map"); return false; }
        }
        const FMaterialShaderMap* ShaderMap = ActiveMaterialResource(Material)->GetGameThreadShaderMap();
        if (!ShaderMap || !ShaderMap->CompiledSuccessfully()) { Error=TEXT("Fixture shader map is unavailable after map initialization"); return false; }
        TArray<TSharedPtr<FJsonValue>> Residents; TMap<FShaderId,TShaderRef<FShader>> Shaders; ShaderMap->GetShaderList(Shaders);
        for (const auto& Pair : Shaders)
        {
            const auto Ref=Pair.Value; const FVertexFactoryType* VF=Ref->GetVertexFactoryType(Ref.GetShaderMap()->GetPointerTable());
            auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("shader_type"),Ref.GetType()->GetName());
            Row->SetStringField(TEXT("vertex_factory"),VF ? VF->GetName() : TEXT("")); Row->SetNumberField(TEXT("permutation_id"),Pair.Key.PermutationId);
            Row->SetStringField(TEXT("shader_pipeline"),PipelineName(Pair.Key.ShaderPipelineName));
            Row->SetStringField(TEXT("output_hash"),Ref->GetOutputHash().ToString()); Residents.Add(MakeShared<FJsonValueObject>(Row));
        }
        for (const FString& Type:TArray<FString>{TEXT("FSceneCapturePS"),TEXT("FScreenVS"),TEXT("FScreenPassVS")})
        {
            auto Selection=MakeShared<FJsonObject>(); Selection->SetStringField(TEXT("shader_type"),Type); Selection->SetNumberField(TEXT("permutation_id"),0);
            const auto Ref=ResolveSceneShader(Selection,nullptr);
            if (!Ref.IsValid()) { Error=TEXT("Fixture global shader is not resident"); return false; }
            Selection->SetStringField(TEXT("vertex_factory"),TEXT("")); Selection->SetStringField(TEXT("shader_pipeline"),TEXT(""));
            Selection->SetStringField(TEXT("output_hash"),Ref->GetOutputHash().ToString()); Residents.Add(MakeShared<FJsonValueObject>(Selection));
        }
        TArray<TSharedPtr<FJsonValue>> Assets;
        if (!SnapshotScenePackages(MapName,Asset,Destination,Assets,Error)) return false;
        auto Scene=MakeShared<FJsonObject>(); Scene->SetNumberField(TEXT("schemaVersion"),1); Scene->SetStringField(TEXT("kind"),TEXT("unreal_scene_v1"));
        Scene->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString()); Scene->SetStringField(TEXT("map"),MapName); Scene->SetStringField(TEXT("material"),Asset);
        Scene->SetArrayField(TEXT("assets"),Assets); Scene->SetArrayField(TEXT("resident_shaders"),Residents); Scene->SetNumberField(TEXT("warmup_frames"),2);
        auto Rendering=MakeShared<FJsonObject>(); Rendering->SetStringField(TEXT("capture_source"),bPostProcess ? TEXT("final_color_hdr") : TEXT("scene_color_hdr"));
        Rendering->SetBoolField(TEXT("nanite"),false); Rendering->SetBoolField(TEXT("post_processing"),bPostProcess); Rendering->SetBoolField(TEXT("tone_mapper"),false); Scene->SetObjectField(TEXT("rendering"),Rendering);
        auto Comparison=MakeShared<FJsonObject>(); Comparison->SetNumberField(TEXT("absolute"),.0001); Comparison->SetNumberField(TEXT("relative"),.0001); Scene->SetObjectField(TEXT("comparison"),Comparison);
        TArray<TSharedPtr<FJsonValue>> Cases;
        for (int32 Index=0; Index<3; ++Index)
        {
            auto Case=MakeShared<FJsonObject>(); Case->SetStringField(TEXT("id"),FString::Printf(TEXT("view-%d"),Index));
            Case->SetNumberField(TEXT("width"),Index==0 ? 64 : 96); Case->SetNumberField(TEXT("height"),Index==2 ? 64 : 96);
            Case->SetArrayField(TEXT("location"),Numbers({180.,Index==2 ? 70. : 0.,Index==1 ? 50. : 0.}));
            const FRotator Rotation=(-FVector(180,Index==2 ? 70 : 0,Index==1 ? 50 : 0)).Rotation();
            Case->SetArrayField(TEXT("rotation"),Numbers({Rotation.Pitch,Rotation.Yaw,Rotation.Roll})); Case->SetNumberField(TEXT("fov"),60);
            Cases.Add(MakeShared<FJsonValueObject>(Case));
        }
        Scene->SetArrayField(TEXT("cases"),Cases);
        Scene->SetObjectField(TEXT("host_environment"),SceneEnvironment());
        if (!WriteJson(Destination/TEXT("scene.json"),Scene)) return false;
        TArray<FString> Files; IFileManager::Get().FindFilesRecursive(Files,*GShaderCompilingManager->GetAbsoluteShaderDebugInfoDirectory(),TEXT("*.usf"),true,false);
        TArray<TSharedPtr<FJsonValue>> Dumps;
        for (const FString& File:Files)
        {
            if (IFileManager::Get().GetTimeStamp(*File)<Started || !File.Contains(ObjectName)) continue;
            FString Text; FFileHelper::LoadFileToString(Text,*File); if (!Text.Contains(TEXT("/* BASE64_ENV\n"))) continue;
            const FString Relative=FString::Printf(TEXT("dump-%05d.usf"),Dumps.Num());
            if (IFileManager::Get().Copy(*(Destination/Relative),*File)!=COPY_OK) continue;
            auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("file"),Relative); Row->SetStringField(TEXT("origin"),File); Dumps.Add(MakeShared<FJsonValueObject>(Row));
        }
        auto Index=Catalog(); Index->SetStringField(TEXT("material"),Asset); Index->SetArrayField(TEXT("debug_dumps"),Dumps);
        Index->SetStringField(TEXT("fixture_kind"),Kind);
        Index->SetStringField(TEXT("scene"),TEXT("scene.json")); Index->SetBoolField(TEXT("outputs_validated"),false);
        if (Dumps.IsEmpty()) { Error=TEXT("No fresh ordinary material debug dumps were generated"); return false; }
        return WriteJson(Destination/TEXT("material-capture.json"),Index);
    }

    bool CaptureScene(const FString& PlanFile, const FString& Destination, FString& Error)
    {
        if (!GEditor || !GIsClient || GUsingNullRHI || IFileManager::Get().DirectoryExists(*Destination)) { Error=TEXT("Scene capture requires client rendering and a new directory"); return false; }
        auto Plan=ReadJson(PlanFile); if (!Plan) { Error=TEXT("Missing scene capture plan"); return false; }
        const FString MapName=Plan->GetStringField(TEXT("map")),Asset=Plan->GetStringField(TEXT("material"));
        const TSharedPtr<FJsonObject>* CaptureRendering=nullptr; Plan->TryGetObjectField(TEXT("rendering"),CaptureRendering);
        bool bMaterialOnly=false; if (CaptureRendering) (*CaptureRendering)->TryGetBoolField(TEXT("material_only"),bMaterialOnly);
        if (bMaterialOnly && (!MapName.IsEmpty() || (*CaptureRendering)->GetStringField(TEXT("capture_source"))!=TEXT("ui_material")))
        { Error=TEXT("Material-only capture requires ui_material and an empty map path"); return false; }
        if (!bMaterialOnly)
        {
            UWorld* World=UEditorLoadingAndSavingUtils::LoadMap(FPackageName::LongPackageNameToFilename(MapName,FPackageName::GetMapPackageExtension()));
            if (!World || !World->Scene || !World->Scene->GetRenderScene()) { Error=TEXT("Could not load a real renderer scene"); return false; }
        }
        if (auto* CVar=IConsoleManager::Get().FindConsoleVariable(TEXT("r.DumpShaderDebugInfo"))) CVar->Set(1,ECVF_SetByCode);
        const FDateTime Started=FDateTime::UtcNow();
        UMaterialInterface* Material=Asset.IsEmpty() ? nullptr : LoadObject<UMaterialInterface>(nullptr,*Asset);
        if (!Asset.IsEmpty() && !Material) { Error=TEXT("Could not load target material"); return false; }
        if (CaptureRendering && (*CaptureRendering)->HasField(TEXT("capture_source")) &&
            (*CaptureRendering)->GetStringField(TEXT("capture_source"))==TEXT("ui_material") && (!Material || Material->GetMaterial()->MaterialDomain!=MD_UI))
        { Error=TEXT("UI capture requires a UI-domain material"); return false; }
        if (Material)
        {
            // Regenerate the in-memory material shader-map id so DDC cannot satisfy the request
            // without producing observed jobs. The worker never saves these project assets.
            Material->GetMaterial()->PostEditChange();
            Material->GetMaterial()->ForceRecompileForRendering(EMaterialShaderPrecompileMode::Synchronous);
        }
        FAssetCompilingManager::Get().FinishAllCompilation(); GShaderCompilingManager->FinishAllCompilation(); FlushRenderingCommands();
        TArray<TSharedPtr<FJsonValue>> Residents;
        if (Material)
        {
            const auto* Resource=ActiveMaterialResource(Material); const auto* Map=Resource ? Resource->GetGameThreadShaderMap() : nullptr;
            if (!Map || !Map->CompiledSuccessfully()) { Error=TEXT("Target material has no successfully compiled shader map"); return false; }
            TMap<FShaderId,TShaderRef<FShader>> Shaders; Map->GetShaderList(Shaders);
            for (const auto& Pair:Shaders)
            {
                const auto Ref=Pair.Value; const auto* VF=Ref->GetVertexFactoryType(Ref.GetShaderMap()->GetPointerTable());
                auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("shader_type"),Ref.GetType()->GetName()); Row->SetStringField(TEXT("vertex_factory"),VF ? VF->GetName() : TEXT(""));
                Row->SetStringField(TEXT("shader_pipeline"),PipelineName(Pair.Key.ShaderPipelineName)); Row->SetNumberField(TEXT("permutation_id"),Pair.Key.PermutationId);
                Row->SetStringField(TEXT("output_hash"),Ref->GetOutputHash().ToString()); Residents.Add(MakeShared<FJsonValueObject>(Row));
            }
        }
        const TArray<TSharedPtr<FJsonValue>>* Globals=nullptr;
        if (Plan->TryGetArrayField(TEXT("global_shaders"),Globals))
        for (const auto& Value:*Globals)
        {
            auto Selection=Value->AsObject(); const auto Ref=ResolveSceneShader(Selection,nullptr);
            if (!Ref.IsValid()) { Error=TEXT("Requested Global shader/permutation is not resident in this RHI"); return false; }
            auto Row=MakeShared<FJsonObject>(); Row->Values=Selection->Values; Row->SetStringField(TEXT("vertex_factory"),TEXT("")); Row->SetStringField(TEXT("shader_pipeline"),TEXT(""));
            Row->SetStringField(TEXT("output_hash"),Ref->GetOutputHash().ToString()); Residents.Add(MakeShared<FJsonValueObject>(Row));
        }
        const TArray<TSharedPtr<FJsonValue>>* Selections=nullptr;
        if (Plan->TryGetArrayField(TEXT("shader_selections"),Selections))
        for (const auto& Value:*Selections)
        {
            auto Selection=Value->AsObject(); const auto Ref=ResolveSceneShader(Selection,Material,Plan);
            if (!Ref.IsValid()) { Error=TEXT("Project shader provider could not resolve a selected resident shader"); return false; }
            auto Row=MakeShared<FJsonObject>(); Row->Values=Selection->Values; FString Unused;
            if (!Row->TryGetStringField(TEXT("vertex_factory"),Unused)) Row->SetStringField(TEXT("vertex_factory"),TEXT(""));
            if (!Row->TryGetStringField(TEXT("shader_pipeline"),Unused)) Row->SetStringField(TEXT("shader_pipeline"),TEXT(""));
            Row->SetStringField(TEXT("output_hash"),Ref->GetOutputHash().ToString()); Residents.Add(MakeShared<FJsonValueObject>(Row));
        }
        IFileManager::Get().MakeDirectory(*Destination,true); TArray<TSharedPtr<FJsonValue>> Assets,MissingSoft;
        const TArray<TSharedPtr<FJsonValue>>* Additional=nullptr; Plan->TryGetArrayField(TEXT("additional_packages"),Additional);
        if (!SnapshotScenePackages(MapName,Asset,Destination,Assets,Error,Additional,&MissingSoft)) return false;
        auto Scene=MakeShared<FJsonObject>(); Scene->Values=Plan->Values; Scene->RemoveField(TEXT("global_shaders"));
        Scene->RemoveField(TEXT("shader_selections"));
        Scene->SetStringField(TEXT("kind"),TEXT("unreal_scene_v1")); Scene->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());
        Scene->SetArrayField(TEXT("assets"),Assets); Scene->SetArrayField(TEXT("resident_shaders"),Residents);
        if (!MissingSoft.IsEmpty()) Scene->SetArrayField(TEXT("unresolved_soft_packages"),MissingSoft);
        Scene->SetObjectField(TEXT("host_environment"),SceneEnvironment());
        if (!WriteJson(Destination/TEXT("scene.json"),Scene)) return false;
        TArray<FString> Files; IFileManager::Get().FindFilesRecursive(Files,*GShaderCompilingManager->GetAbsoluteShaderDebugInfoDirectory(),TEXT("*.usf"),true,false);
        TArray<TSharedPtr<FJsonValue>> Dumps; const FString MaterialName=FPackageName::GetShortName(Asset);
        for (const FString& File:Files)
        {
            if (!Material || IFileManager::Get().GetTimeStamp(*File)<Started || !File.Contains(MaterialName)) continue;
            FString Text; FFileHelper::LoadFileToString(Text,*File); if (!Text.Contains(TEXT("/* BASE64_ENV\n"))) continue;
            const FString Relative=FString::Printf(TEXT("dump-%05d.usf"),Dumps.Num());
            if (IFileManager::Get().Copy(*(Destination/Relative),*File)!=COPY_OK) continue;
            auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("file"),Relative); Row->SetStringField(TEXT("origin"),File); Dumps.Add(MakeShared<FJsonValueObject>(Row));
        }
        if (Material && Dumps.IsEmpty()) { Error=TEXT("No fresh material debug jobs were generated for the scene; no capture claim is made"); return false; }
        auto Index=Catalog(); Index->SetStringField(TEXT("material"),Asset); Index->SetArrayField(TEXT("debug_dumps"),Dumps); Index->SetStringField(TEXT("scene"),TEXT("scene.json"));
        Index->SetBoolField(TEXT("outputs_validated"),false); return WriteJson(Destination/TEXT("material-capture.json"),Index);
    }

    // An isolated worker changes only the public inline RHI code resource, never the material graph,
    // shader-map contents, compiler cache, installed engine or cooked packages. Resource indices stay fixed.
    static bool SwapSceneCode(const TShaderRef<FShader>& Shader, const TRefCountPtr<FShaderMapResourceCode>& Code, FString& Error)
    {
        FShaderMapResource* Resource=Shader.GetResource();
        if (!Resource || Resource->GetFriendlyName()!=TEXT("InlineCode")) { Error=TEXT("Scene substitution requires an editor inline-code shader map"); return false; }
        FlushRenderingCommands();
        FShaderMapBase* Map=const_cast<FShaderMapBase*>(Shader.GetShaderMap());
        FShaderMapResourceCode* Target=Map->GetResourceCode();
        Target->ShaderHashes=Code->ShaderHashes; Target->ShaderCodeResources=Code->ShaderCodeResources;
        // The base finalizer creates a fresh RHI resource with valid index storage. Releasing the
        // old resource in place would permanently zero its shader count and invalidate draw commands.
        // Keep frozen FShader binding metadata/indices intact; no map is saved or added to DDC.
        Map->FShaderMapBase::FinalizeContent();
        FlushRenderingCommands(); return true;
    }

    static bool ReadSceneCode(const FString& Artifact, const FString& Compilation, const TShaderRef<FShader>& Shader,
        TRefCountPtr<FShaderMapResourceCode>& Code, FString& Error)
    {
        auto Receipt=ReadJson(Compilation); TArray<uint8> Bytes;
        if (!Receipt || !Receipt->GetBoolField(TEXT("compiled")) || Receipt->GetStringField(TEXT("artifact_encoding"))!=TEXT("uncompressed_rhi_shader_code_v1") ||
            Receipt->GetStringField(TEXT("artifact_sha256"))!=HashFile(Artifact) || !FFileHelper::LoadFileToArray(Bytes,*Artifact) || Bytes.Num()<8)
        { Error=TEXT("Scene artifact identity or encoding is invalid"); return false; }
        const auto* Resource=static_cast<FShaderMapResource_InlineCode*>(Shader.GetResource());
        Code=new FShaderMapResourceCode(*Resource->Code);
        const int32 Index=Shader->GetResourceIndex(); FShaderCodeResource& Entry=Code->ShaderCodeResources[Index];
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 6
        Entry.PopulateFromComposite(FCompositeBuffer(Entry.GetCacheBuffer().GetSegments()[0],FSharedBuffer::Clone(Bytes.GetData(),Bytes.Num())),FCompressedBuffer());
#else
        Entry.PopulateFromComposite(FCompositeBuffer(Entry.GetCacheBuffer().GetSegments()[0],FSharedBuffer::Clone(Bytes.GetData(),Bytes.Num())));
#endif
        Entry.PopulateHeader(Bytes.Num(),FShaderCodeReader(Bytes).GetShaderCodeSize(),Shader->GetFrequency());
        FCompiledShaderHash Hash; Hash.FromString(Receipt->GetStringField(TEXT("output_hash"))); Code->ShaderHashes[Index]=Hash;
        return true;
    }

    // GPU time of one SceneCapture2D render, in microseconds (the RHI converts
    // RQT_AbsoluteTime to microseconds on D3D12 and Vulkan). The whole capture is
    // timed, so a shader-level change is diluted by every other pass of the view.
    static double TimeCapture(USceneCaptureComponent2D* Component)
    {
        FRenderQueryRHIRef Begin, End;
        ENQUEUE_RENDER_COMMAND(CysfTimingBegin)([&Begin](FRHICommandListImmediate& RHICmdList)
        { Begin = RHICreateRenderQuery(RQT_AbsoluteTime); RHICmdList.EndRenderQuery(Begin); });
        ++GFrameCounter; Component->CaptureScene();
        ENQUEUE_RENDER_COMMAND(CysfTimingEnd)([&End](FRHICommandListImmediate& RHICmdList)
        { End = RHICreateRenderQuery(RQT_AbsoluteTime); RHICmdList.EndRenderQuery(End); RHICmdList.ImmediateFlush(EImmediateFlushType::DispatchToRHIThread); });
        FlushRenderingCommands();
        uint64 First = 0, Last = 0; bool bRead = false;
        ENQUEUE_RENDER_COMMAND(CysfTimingRead)([&](FRHICommandListImmediate& RHICmdList)
        {
            RHICmdList.ImmediateFlush(EImmediateFlushType::FlushRHIThread);
            bRead = RHIGetRenderQueryResult(Begin, First, true) && RHIGetRenderQueryResult(End, Last, true);
            Begin.SafeRelease(); End.SafeRelease();
        });
        FlushRenderingCommands();
        return bRead && Last >= First ? double(Last - First) : -1.0;
    }

    bool RenderScene(const FString& RequestFile, const FString& Destination, FString& Error)
    {
        if (!GEditor || !GDynamicRHI || GUsingNullRHI || IFileManager::Get().DirectoryExists(*Destination)) { Error=TEXT("Scene validation requires a real editor RHI and new directory"); return false; }
        auto Request=ReadJson(RequestFile); if (!Request) { Error=TEXT("Missing scene request"); return false; }
        const FString SceneFile=Request->GetStringField(TEXT("scene")), SceneRoot=FPaths::GetPath(SceneFile);
        auto Scene=ReadJson(SceneFile), Capture=ReadJson(Request->GetStringField(TEXT("capture"))/TEXT("capture.json"));
        if (!Scene || !Capture || Scene->GetStringField(TEXT("engine_version"))!=FEngineVersion::Current().ToString() || Capture->GetStringField(TEXT("engine_version"))!=FEngineVersion::Current().ToString())
        { Error=TEXT("Scene and capture require the exact engine build"); return false; }
        if (ShaderFormatToLegacyShaderPlatform(FName(*Capture->GetObjectField(TEXT("selection"))->GetStringField(TEXT("shader_format"))))!=GMaxRHIShaderPlatform)
        { Error=TEXT("Scene RHI differs from captured shader format"); return false; }
        for (const auto& Value:Scene->GetArrayField(TEXT("assets")))
        {
            const auto Row=Value->AsObject(); const FString File=FPackageName::LongPackageNameToFilename(Row->GetStringField(TEXT("package")),Row->GetStringField(TEXT("extension")));
            if (HashFile(File)!=Row->GetStringField(TEXT("sha256")) || HashFile(SceneRoot/Row->GetStringField(TEXT("file")))!=Row->GetStringField(TEXT("sha256")))
            { Error=TEXT("Scene active or snapshotted asset differs: ")+File; return false; }
        }
        const TArray<TSharedPtr<FJsonValue>>* MissingSoft=nullptr;
        if (Scene->TryGetArrayField(TEXT("unresolved_soft_packages"),MissingSoft))
        for (const auto& Value:*MissingSoft)
            if (FPackageName::DoesPackageExist(Value->AsString())) { Error=TEXT("A previously unresolved soft package is now present; recapture the project context"); return false; }
        const TSharedPtr<FJsonObject>* RenderingPtr=nullptr; Scene->TryGetObjectField(TEXT("rendering"),RenderingPtr);
        const auto Rendering=RenderingPtr ? *RenderingPtr : MakeShared<FJsonObject>();
        bool bMaterialOnly=false; Rendering->TryGetBoolField(TEXT("material_only"),bMaterialOnly);
        if (bMaterialOnly && (Rendering->GetStringField(TEXT("capture_source"))!=TEXT("ui_material") || !Scene->GetStringField(TEXT("map")).IsEmpty()))
        { Error=TEXT("Material-only replay requires ui_material and an empty map path"); return false; }
        UWorld* World=nullptr;
        if (!bMaterialOnly)
        {
        World=UEditorLoadingAndSavingUtils::LoadMap(FPackageName::LongPackageNameToFilename(Scene->GetStringField(TEXT("map")),FPackageName::GetMapPackageExtension()));
        if (!World) { Error=TEXT("Could not load scene map"); return false; }
        if (!World->Scene || !World->Scene->GetRenderScene()) { Error=TEXT("A real renderer scene is required; the commandlet must enable its client rendering flag"); return false; }
        World->UpdateWorldComponents(false,false); World->SendAllEndOfFrameUpdates(); FlushRenderingCommands();
        for (TActorIterator<AStaticMeshActor> It(World);It;++It)
        {
            auto* Mesh=It->GetStaticMeshComponent(); Mesh->RecreateRenderState_Concurrent();
            UE_LOG(LogTemp,Display,TEXT("CyShaderForge scene mesh %s registered=%d visible=%d renderstate=%d location=%s"),*It->GetName(),Mesh->IsRegistered(),Mesh->IsVisible(),Mesh->IsRenderStateCreated(),*It->GetActorLocation().ToString());
        }
        World->SendAllEndOfFrameUpdates(); FlushRenderingCommands();
        }
        UMaterialInterface* Material=Scene->GetStringField(TEXT("material")).IsEmpty() ? nullptr : LoadObject<UMaterialInterface>(nullptr,*Scene->GetStringField(TEXT("material")));
        FAssetCompilingManager::Get().FinishAllCompilation(); GShaderCompilingManager->FinishAllCompilation(); FlushRenderingCommands();
        const auto Environment=SceneEnvironment();
        const TSharedPtr<FJsonObject>* CapturedEnvironment=nullptr;
        if (Scene->TryGetObjectField(TEXT("host_environment"),CapturedEnvironment))
        {
            if ((*CapturedEnvironment)->GetStringField(TEXT("project_sha256"))!=Environment->GetStringField(TEXT("project_sha256"))) { Error=TEXT("Scene project descriptor changed; capture a new scene context"); return false; }
            for (const FString& Key:TArray<FString>{TEXT("project_config"),TEXT("engine_config"),TEXT("plugin_config"),TEXT("modules")})
                if (!SameHashObject((*CapturedEnvironment)->GetObjectField(Key),Environment->GetObjectField(Key))) { Error=TEXT("Scene configuration or module binary changed: ")+Key; return false; }
        }
        if (auto* CVar=IConsoleManager::Get().FindConsoleVariable(TEXT("r.PSOPrecache.ProxyCreationWhenPSOReady"))) CVar->Set(0,ECVF_SetByCode);
        bool bNanite=false,bPostProcessing=false,bToneMapper=false;
        Rendering->TryGetBoolField(TEXT("nanite"),bNanite); Rendering->TryGetBoolField(TEXT("post_processing"),bPostProcessing); Rendering->TryGetBoolField(TEXT("tone_mapper"),bToneMapper);
        FString SourceMode=TEXT("scene_color_hdr"); Rendering->TryGetStringField(TEXT("capture_source"),SourceMode);
        ESceneCaptureSource CaptureSource=SCS_SceneColorHDR;
        if (SourceMode==TEXT("final_color_hdr")) CaptureSource=SCS_FinalColorHDR;
        else if (SourceMode==TEXT("scene_depth")) CaptureSource=SCS_SceneDepth;
        else if (SourceMode==TEXT("device_depth")) CaptureSource=SCS_DeviceDepth;
        else if (SourceMode==TEXT("normal")) CaptureSource=SCS_Normal;
        else if (SourceMode==TEXT("base_color")) CaptureSource=SCS_BaseColor;
        else if (SourceMode!=TEXT("scene_color_hdr") && SourceMode!=TEXT("ui_material")) { Error=TEXT("Unknown scene capture source"); return false; }
        const bool bUI=SourceMode==TEXT("ui_material");
        const bool bTimedUI=bUI && Scene->GetArrayField(TEXT("cases"))[0]->AsObject()->HasField(TEXT("time_seconds"));
        const double SavedAppTime=FApp::GetCurrentTime(),SavedDelta=FApp::GetDeltaTime();
        ON_SCOPE_EXIT { if (bTimedUI) { FlushRenderingCommands(); FApp::SetCurrentTime(SavedAppTime); FApp::SetDeltaTime(SavedDelta); } };
        bool bOwnSlate=false;
        if (bUI)
        {
            if (!Material || Material->GetMaterial()->MaterialDomain!=MD_UI || bNanite || bPostProcessing || bToneMapper)
            { Error=TEXT("UI rendering requires a UI-domain material without world renderer flags"); return false; }
            if (!FSlateApplication::IsInitialized())
            {
                auto& Module=FModuleManager::LoadModuleChecked<ISlateRHIRendererModule>(TEXT("SlateRHIRenderer"));
                FSlateApplication::InitializeAsStandaloneApplication(Module.CreateSlateRHIRenderer()); bOwnSlate=true;
            }
        }
        ON_SCOPE_EXIT { if (bOwnSlate) { FlushRenderingCommands(); FSlateApplication::Shutdown(); } };
        if (auto* CVar=IConsoleManager::Get().FindConsoleVariable(TEXT("r.Nanite"))) CVar->Set(bNanite ? 1 : 0,ECVF_SetByCode);
        if (!bMaterialOnly) for (TActorIterator<AStaticMeshActor> It(World);It;++It)
        {
            auto* Mesh=It->GetStaticMeshComponent(); UStaticMesh* Geometry=Mesh->GetStaticMesh();
            if (Geometry && Geometry->GetRenderData() && !Geometry->GetRenderData()->IsInitialized()) { Geometry->InitResources(); FlushRenderingCommands(); }
            Mesh->RecreateRenderState_Concurrent();
            UE_LOG(LogTemp,Display,TEXT("CyShaderForge render mesh proxy=%d hidden=%d hiddeneditor=%d shouldrender=%d initialized=%d compiling=%d bound=%s"),Mesh->SceneProxy!=nullptr,It->IsHidden(),It->IsHiddenEd(),Mesh->ShouldRender(),Geometry && Geometry->GetRenderData() && Geometry->GetRenderData()->IsInitialized(),Geometry && Geometry->IsCompiling(),*Mesh->Bounds.ToString());
        }
        if (World) World->SendAllEndOfFrameUpdates(); FlushRenderingCommands();
        const auto Shader=ResolveSceneShader(Capture->GetObjectField(TEXT("selection")),Material,Scene);
        if (!Shader.IsValid() || Shader->GetOutputHash().ToString()!=Request->GetStringField(TEXT("resident_output_hash")) || Shader.GetResource()->GetFriendlyName()!=TEXT("InlineCode"))
        { Error=TEXT("Selected scene shader or resident output identity differs"); return false; }
        const auto BaselineInput=Request->GetObjectField(TEXT("baseline"));
        const auto BaselineReceipt=ReadJson(BaselineInput->GetStringField(TEXT("compilation")));
        if (!BaselineReceipt || BaselineReceipt->GetStringField(TEXT("output_hash"))!=Shader->GetOutputHash().ToString() ||
            BaselineInput->GetStringField(TEXT("source_sha256"))!=Capture->GetObjectField(TEXT("files"))->GetStringField(Capture->GetStringField(TEXT("source"))))
        { Error=TEXT("Compiled original differs from the exact resident shader; scene binding metadata cannot be reused safely"); return false; }
        for (const FString& Role:TArray<FString>{TEXT("baseline"),TEXT("candidate"),TEXT("probe")})
        {
            const auto Input=Request->GetObjectField(Role); const auto Compiled=ReadJson(Input->GetStringField(TEXT("compilation")));
            if (!Compiled || Compiled->GetStringField(TEXT("context_id"))!=Capture->GetStringField(TEXT("context_id")) ||
                Compiled->GetStringField(TEXT("engine_version"))!=FEngineVersion::Current().ToString() ||
                Compiled->GetStringField(TEXT("candidate_sha256"))!=Input->GetStringField(TEXT("source_sha256")) ||
                Compiled->GetStringField(TEXT("artifact_sha256"))!=Input->GetStringField(TEXT("artifact_sha256")))
            { Error=TEXT("Scene phase differs from its compiler source/context/engine identity"); return false; }
            const auto Bindings=Compiled->GetObjectField(TEXT("bindings")),Expected=BaselineReceipt->GetObjectField(TEXT("bindings"));
            if (Bindings->Values.Num()!=Expected->Values.Num()) { Error=TEXT("Scene shader binding count changed"); return false; }
            for (const auto& Pair:Expected->Values)
            {
                if (!Bindings->HasTypedField<EJson::Object>(Pair.Key)) { Error=TEXT("Scene shader resource binding disappeared"); return false; }
                const auto ActualBinding=Bindings->GetObjectField(Pair.Key),ExpectedBinding=Pair.Value->AsObject();
                for (const FString& Field:TArray<FString>{TEXT("buffer"),TEXT("base"),TEXT("size"),TEXT("type")})
                    if (ActualBinding->GetNumberField(Field)!=ExpectedBinding->GetNumberField(Field)) { Error=TEXT("Scene shader binding ABI changed"); return false; }
            }
        }
        auto* Inline=static_cast<FShaderMapResource_InlineCode*>(Shader.GetResource()); TRefCountPtr<FShaderMapResourceCode> Original=new FShaderMapResourceCode(*Inline->Code);
        ON_SCOPE_EXIT { FString RestoreError; SwapSceneCode(Shader,Original,RestoreError); };
        // Cached mesh draw commands can retain the previous RHI shader. Use the normal dynamic renderer path in every phase.
        const TArray<TPair<FString,int32>> Controls={{TEXT("r.MeshDrawCommands.UseCachedCommands"),0},{TEXT("r.MeshDrawCommands.DynamicInstancing"),0},{TEXT("r.AllowOcclusionQueries"),0},{TEXT("r.SceneCapture.EnableViewExtensions"),0}};
        for (const auto& Control:Controls) if (auto* CVar=IConsoleManager::Get().FindConsoleVariable(*Control.Key)) CVar->Set(Control.Value,ECVF_SetByCode);
        IFileManager::Get().MakeDirectory(*Destination,true);
        TArray<TSharedPtr<FJsonValue>> Outputs;
        auto MakeCapture=[&](const TSharedPtr<FJsonObject>& Case,UTextureRenderTarget2D* Target,AActor*& Camera)->USceneCaptureComponent2D*
        {
            Camera=World->SpawnActor<AActor>(); auto* Component=NewObject<USceneCaptureComponent2D>(Camera);
            Camera->AddInstanceComponent(Component); Camera->SetRootComponent(Component); Component->RegisterComponent();
            const auto Location=Case->GetArrayField(TEXT("location")), Rotation=Case->GetArrayField(TEXT("rotation"));
            Component->SetWorldLocation(FVector(Location[0]->AsNumber(),Location[1]->AsNumber(),Location[2]->AsNumber()));
            Component->SetWorldRotation(FRotator(Rotation[0]->AsNumber(),Rotation[1]->AsNumber(),Rotation[2]->AsNumber()));
            Component->FOVAngle=Case->GetNumberField(TEXT("fov")); Component->TextureTarget=Target; Component->CaptureSource=CaptureSource;
            Component->bCaptureEveryFrame=false; Component->bCaptureOnMovement=false;
            // Material blendables need a view state to keep their reusable dynamic instances.
            Component->bAlwaysPersistRenderingState=bPostProcessing;
            Component->ShowFlags=FEngineShowFlags(ESFIM_Game);
            Component->ShowFlags.SetTemporalAA(false); Component->ShowFlags.SetAntiAliasing(false); Component->ShowFlags.SetMotionBlur(false);
            Component->ShowFlags.SetEyeAdaptation(false); Component->ShowFlags.SetTonemapper(bToneMapper); Component->ShowFlags.SetPostProcessing(bPostProcessing);
            return Component;
        };
        for (const FString& Phase:TArray<FString>{TEXT("baseline"),TEXT("repeat"),TEXT("candidate"),TEXT("probe"),TEXT("restored")})
        {
            TRefCountPtr<FShaderMapResourceCode> Code=Original;
            if (Phase!=TEXT("restored"))
            {
                const auto Input=Request->GetObjectField(Phase==TEXT("repeat") ? TEXT("baseline") : Phase);
                if (!ReadSceneCode(Input->GetStringField(TEXT("artifact")),Input->GetStringField(TEXT("compilation")),Shader,Code,Error)) return false;
            }
            if (!SwapSceneCode(Shader,Code,Error)) return false;
            for (const auto& Value:Scene->GetArrayField(TEXT("cases")))
            {
                const auto Case=Value->AsObject(); const int32 Width=Case->GetIntegerField(TEXT("width")), Height=Case->GetIntegerField(TEXT("height"));
                TStrongObjectPtr<UTextureRenderTarget2D> Target(NewObject<UTextureRenderTarget2D>()); Target->ClearColor=bUI ? FLinearColor::Transparent : FLinearColor::Black;
                Target->InitCustomFormat(Width,Height,PF_FloatRGBA,true); Target->UpdateResourceImmediate(true);
                AActor* Camera=nullptr;
                if (bUI)
                {
                    if (bTimedUI)
                    {
                        if (!Case->HasField(TEXT("time_seconds"))) { Error=TEXT("Every timed UI case requires time_seconds"); return false; }
                        FApp::SetCurrentTime(GStartTime+Case->GetNumberField(TEXT("time_seconds"))); FApp::SetDeltaTime(0);
                    }
                    const auto Tint=Case->GetArrayField(TEXT("tint"));
                    FSlateBrush Brush; Brush.DrawAs=ESlateBrushDrawType::Image; Brush.SetResourceObject(Material);
                    Brush.ImageSize=FVector2D(Width,Height);
                    const auto Widget=SNew(SImage).Image(&Brush).ColorAndOpacity(FLinearColor(Tint[0]->AsNumber(),Tint[1]->AsNumber(),Tint[2]->AsNumber(),Tint[3]->AsNumber()));
                    // Fresh widgets and batches in every phase cannot retain the preceding RHI shader.
                    FWidgetRenderer Renderer(false,true); Renderer.SetApplyColorDeficiencyCorrection(false);
                    for (int32 Frame=0;Frame<=Scene->GetIntegerField(TEXT("warmup_frames"));++Frame)
                    { ++GFrameCounter; Renderer.DrawWidget(Target.Get(),Widget,FVector2D(Width,Height),0.f); FlushRenderingCommands(); }
                }
                else
                {
                auto* Component=MakeCapture(Case,Target.Get(),Camera);
                for (int32 Frame=0;Frame<=Scene->GetIntegerField(TEXT("warmup_frames"));++Frame) { ++GFrameCounter; Component->CaptureScene(); FlushRenderingCommands(); }
                }
                TArray<FLinearColor> Pixels;
                if (!Target->GameThread_GetRenderTargetResource()->ReadLinearColorPixels(Pixels) || Pixels.Num()!=Width*Height) { Error=TEXT("Scene readback failed"); return false; }
                const FString Relative=Phase+TEXT("-")+Case->GetStringField(TEXT("id"))+TEXT(".rgba32f");
                if (!FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Pixels.GetData()),Pixels.Num()*sizeof(FLinearColor)),*(Destination/Relative))) return false;
                auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("phase"),Phase); Row->SetStringField(TEXT("id"),Case->GetStringField(TEXT("id")));
                Row->SetNumberField(TEXT("width"),Width); Row->SetNumberField(TEXT("height"),Height); Row->SetStringField(TEXT("file"),Relative); Row->SetStringField(TEXT("sha256"),HashFile(Destination/Relative));
                if (bTimedUI) Row->SetNumberField(TEXT("game_time_seconds"),FApp::GetCurrentTime()-GStartTime);
                Row->SetBoolField(TEXT("rhi_shader_created"),Shader.GetResource()->HasShader(Shader->GetResourceIndex()));
                Row->SetStringField(TEXT("rhi_shader_hash"),Shader.GetResource()->GetShaderHash(Shader->GetResourceIndex()).ToString());
                Outputs.Add(MakeShared<FJsonValueObject>(Row)); if (Camera) World->DestroyActor(Camera); FlushRenderingCommands();
            }
        }
        TSharedPtr<FJsonObject> Timing;
        const TSharedPtr<FJsonObject>* TimingPlan=nullptr;
        if (!bUI && Scene->TryGetObjectField(TEXT("timing"),TimingPlan) && TimingPlan->IsValid())
        {
            // Same method as standalone experiments: alternate baseline/candidate order
            // every round, untimed warmup captures, then individually timed captures.
            const int32 Rounds=FMath::Clamp((*TimingPlan)->GetIntegerField(TEXT("rounds")),1,16);
            const int32 Warmup=FMath::Clamp((*TimingPlan)->GetIntegerField(TEXT("warmup")),0,256);
            const int32 Samples=FMath::Clamp((*TimingPlan)->GetIntegerField(TEXT("samples")),3,256);
            TMap<FString,TRefCountPtr<FShaderMapResourceCode>> Codes;
            for (const FString& Role:TArray<FString>{TEXT("baseline"),TEXT("candidate")})
            {
                const auto Input=Request->GetObjectField(Role); TRefCountPtr<FShaderMapResourceCode> Code;
                if (!ReadSceneCode(Input->GetStringField(TEXT("artifact")),Input->GetStringField(TEXT("compilation")),Shader,Code,Error)) return false;
                Codes.Add(Role,Code);
            }
            TArray<TSharedPtr<FJsonValue>> TimedCases;
            for (const auto& Value:Scene->GetArrayField(TEXT("cases")))
            {
                const auto Case=Value->AsObject(); const int32 Width=Case->GetIntegerField(TEXT("width")), Height=Case->GetIntegerField(TEXT("height"));
                TStrongObjectPtr<UTextureRenderTarget2D> Target(NewObject<UTextureRenderTarget2D>()); Target->ClearColor=FLinearColor::Black;
                Target->InitCustomFormat(Width,Height,PF_FloatRGBA,true); Target->UpdateResourceImmediate(true);
                AActor* Camera=nullptr; auto* Component=MakeCapture(Case,Target.Get(),Camera);
                TArray<TSharedPtr<FJsonValue>> RoundRows;
                for (int32 Round=0;Round<Rounds;++Round)
                {
                    auto Row=MakeShared<FJsonObject>(); TArray<TSharedPtr<FJsonValue>> Order;
                    const TArray<FString> Roles=Round%2==0 ? TArray<FString>{TEXT("baseline"),TEXT("candidate")} : TArray<FString>{TEXT("candidate"),TEXT("baseline")};
                    for (const FString& Role:Roles)
                    {
                        if (!SwapSceneCode(Shader,Codes[Role],Error)) return false;
                        for (int32 Frame=0;Frame<Warmup;++Frame) { ++GFrameCounter; Component->CaptureScene(); FlushRenderingCommands(); }
                        TArray<TSharedPtr<FJsonValue>> Values;
                        for (int32 Sample=0;Sample<Samples;++Sample)
                        {
                            const double Microseconds=TimeCapture(Component);
                            if (Microseconds<0) { Error=TEXT("GPU timestamp query failed during scene timing"); return false; }
                            Values.Add(MakeShared<FJsonValueNumber>(Microseconds));
                        }
                        Row->SetArrayField(Role,Values); Order.Add(MakeShared<FJsonValueString>(Role));
                    }
                    Row->SetArrayField(TEXT("order"),Order); RoundRows.Add(MakeShared<FJsonValueObject>(Row));
                }
                auto CaseRow=MakeShared<FJsonObject>(); CaseRow->SetStringField(TEXT("id"),Case->GetStringField(TEXT("id"))); CaseRow->SetArrayField(TEXT("rounds"),RoundRows);
                TimedCases.Add(MakeShared<FJsonValueObject>(CaseRow));
                World->DestroyActor(Camera); FlushRenderingCommands();
            }
            if (!SwapSceneCode(Shader,Original,Error)) return false;
            Timing=MakeShared<FJsonObject>(); Timing->SetStringField(TEXT("unit"),TEXT("microseconds"));
            Timing->SetStringField(TEXT("clock"),TEXT("RHI RQT_AbsoluteTime around one SceneCapture2D render"));
            Timing->SetNumberField(TEXT("rounds"),Rounds); Timing->SetNumberField(TEXT("warmup"),Warmup); Timing->SetNumberField(TEXT("samples"),Samples);
            const auto* Stable=IConsoleManager::Get().FindConsoleVariable(TEXT("D3D12.StablePowerState"));
            Timing->SetNumberField(TEXT("d3d12_stable_power_state"),Stable ? Stable->GetInt() : -1);
            Timing->SetArrayField(TEXT("cases"),TimedCases);
        }
        auto Hardware=MakeShared<FJsonObject>(); Hardware->SetStringField(TEXT("name"),GRHIAdapterName); Hardware->SetNumberField(TEXT("vendor_id"),GRHIVendorId); Hardware->SetNumberField(TEXT("device_id"),GRHIDeviceId);
        Hardware->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion); Hardware->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion); Hardware->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate);
        auto Result=MakeShared<FJsonObject>(); Result->SetNumberField(TEXT("schemaVersion"),1); Result->SetStringField(TEXT("workload_id"),TEXT("unreal_scene_v1"));
        Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString()); Result->SetStringField(TEXT("backend"),GDynamicRHI->GetName()); Result->SetObjectField(TEXT("hardware"),Hardware);
        Result->SetStringField(TEXT("scene_sha256"),HashFile(SceneFile)); Result->SetStringField(TEXT("request_sha256"),HashFile(RequestFile)); Result->SetArrayField(TEXT("outputs"),Outputs);
        Result->SetStringField(TEXT("plugin_sha256"),HashFile(FModuleManager::Get().GetModuleFilename(TEXT("CyShaderForge"))));
        Result->SetBoolField(TEXT("benchmarked"),Timing.IsValid()); Result->SetBoolField(TEXT("cook_enabled"),false);
        if (Timing.IsValid()) Result->SetObjectField(TEXT("timing"),Timing);
        Result->SetObjectField(TEXT("rendering"),Rendering);
        if (bUI)
        {
            auto Profile=MakeShared<FJsonObject>(); Profile->SetStringField(TEXT("renderer"),TEXT("slate_simage_v1"));
            Profile->SetStringField(TEXT("target"),TEXT("linear_rgba16f")); Profile->SetStringField(TEXT("clear"),TEXT("transparent"));
            Profile->SetBoolField(TEXT("gamma_correction"),false); Profile->SetBoolField(TEXT("color_deficiency_correction"),false);
            Profile->SetNumberField(TEXT("delta_time"),0); Profile->SetBoolField(TEXT("material_time_frozen"),false);
            if (bTimedUI) { Profile->SetBoolField(TEXT("game_time_frozen"),true); Profile->SetBoolField(TEXT("real_time_frozen"),false); Profile->SetStringField(TEXT("time_source"),TEXT("case_time_seconds")); }
            if (bMaterialOnly) { Profile->SetBoolField(TEXT("material_only"),true); Profile->SetBoolField(TEXT("target_map_loaded"),false); }
            Result->SetObjectField(TEXT("ui_profile"),Profile);
        }
        Result->SetObjectField(TEXT("host_environment"),SceneEnvironment());
        Result->SetStringField(TEXT("conditions"),bUI ? FString::Printf(TEXT("Isolated editor; UI-domain material rendered as an SImage by FWidgetRenderer; declared dimensions and RGBA tint; linear RGBA16F, transparent clear, gamma and color-deficiency correction disabled; per-case warmup=%d; delta time zero; material time uniforms are not frozen; static materials only; external load/clocks/power uncontrolled"),Scene->GetIntegerField(TEXT("warmup_frames"))) : FString::Printf(TEXT("Isolated editor; declared map/cameras; RGBA16F %s, Nanite=%d postprocessing=%d tone_mapper=%d; no TAA/motion blur/eye adaptation; cached mesh commands and dynamic instancing disabled; per-case warmup=%d; no world simulation tick; external load/clocks/power uncontrolled"),*SourceMode,bNanite,bPostProcessing,bToneMapper,Scene->GetIntegerField(TEXT("warmup_frames"))));
        if (bTimedUI) Result->SetStringField(TEXT("conditions"),FString::Printf(TEXT("Isolated editor; Slate SImage; declared dimensions, RGBA tints and per-case game time; linear RGBA16F transparent clear; gamma/color-deficiency correction disabled; widget/app delta zero; game time fixed identically in all five phases; real time is not frozen; per-case warmup=%d; external load/clocks/power uncontrolled"),Scene->GetIntegerField(TEXT("warmup_frames"))));
        Result->SetStringField(TEXT("substitution"),TEXT("isolated_editor_inline_code_v1"));
        return WriteJson(Destination/TEXT("scene-readbacks.json"),Result);
    }
}
