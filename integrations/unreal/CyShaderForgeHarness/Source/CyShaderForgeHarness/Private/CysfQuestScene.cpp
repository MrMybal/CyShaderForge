#include "CysfQuestScene.h"
#include "CysfRuntimeOverride.h"
#include "CysfQuestPlan.h"
#include "Components/MeshComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/Engine.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/StaticMesh.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "Engine/PostProcessVolume.h"
#include "EngineUtils.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "IHeadMountedDisplay.h"
#include "IXRTrackingSystem.h"
#include "MaterialShared.h"
#include "Materials/MaterialInterface.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "RenderingThread.h"
#include "Runtime/Launch/Resources/Version.h"
#include "RHICommandList.h"
#include "RHIStrings.h"
#include "Serialization/JsonSerializer.h"
#include "SceneView.h"
#include "SceneViewExtension.h"
#include "UObject/StrongObjectPtr.h"

// Public engine sequence controls, restricted to one owned capture target.
// No world time, main viewport, XR pose or compositor state is overridden.
class FCysfTemporalReplay final : public FSceneViewExtensionBase
{
    const FRenderTarget* Target;
    uint32 Index;
    bool bEnabled=true;
public:
    int32 ViewSetups=0;
    uint32 FrameIndex=MAX_uint32,OutputFrameIndex=MAX_uint32;
    FCysfTemporalReplay(const FAutoRegister& AutoRegister,const FRenderTarget* InTarget,uint32 InIndex)
        : FSceneViewExtensionBase(AutoRegister),Target(InTarget),Index(InIndex) {}
    virtual void SetupViewFamily(FSceneViewFamily&) override {}
    virtual void BeginRenderViewFamily(FSceneViewFamily&) override {}
    void Deactivate() {bEnabled=false;}
    virtual void SetupView(FSceneViewFamily& Family,FSceneView& View) override
    {
        if (!bEnabled || !View.bIsSceneCapture || Family.RenderTarget!=Target || !View.State)return;
        View.OverrideFrameIndexValue=Index;View.OverrideOutputFrameIndexValue=Index;
        FrameIndex=View.OverrideFrameIndexValue.GetValue();OutputFrameIndex=View.OverrideOutputFrameIndexValue.GetValue();++ViewSetups;
    }
protected:
    virtual bool IsActiveThisFrame_Internal(const FSceneViewExtensionContext& Context) const override
    {return bEnabled && Context.Viewport==nullptr;}
};

static TSharedRef<FJsonObject> QuestHardware()
{
    auto R=MakeShared<FJsonObject>();
    R->SetStringField(TEXT("gpu"),GRHIAdapterName);R->SetNumberField(TEXT("vendor_id"),GRHIVendorId);
    R->SetNumberField(TEXT("device_id"),GRHIDeviceId);R->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion);
    R->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion);R->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate);
    return R;
}

bool CysfTickQuestScene(float DeltaSeconds)
{
    FString Destination;
    if (!FParse::Value(FCommandLine::Get(),TEXT("CysfQuestSceneReport="),Destination)) return false;
    FString RequestedMap=TEXT("/Game/CysfScene/Scene");FParse::Value(FCommandLine::Get(),TEXT("CysfQuestSceneMap="),RequestedMap);
    UWorld* World=nullptr;
    if (GEngine) for (const auto& Context:GEngine->GetWorldContexts())
        if (Context.World() && Context.World()->IsGameWorld() && Context.World()->GetOutermost()->GetName()==RequestedMap) {World=Context.World();break;}
    if (!World) return true;
    Destination=FPaths::ConvertRelativePathToFull(Destination);
    static const FCysfQuestPlan Plan=CysfReadQuestPlan(Destination);
    static bool bAppliedRendering=false;
    if (!bAppliedRendering)
    {
        if (Plan.BackbufferDitherBits>=0)
        {
            auto* CVar=IConsoleManager::Get().FindConsoleVariable(TEXT("r.BackbufferQuantizationDitheringOverride"));
            checkf(CVar,TEXT("This renderer does not expose the requested quantization dither override"));
            // Only this qualification process changes; no project/device configuration is saved.
            CVar->Set(Plan.BackbufferDitherBits,ECVF_SetByCode);
            checkf(CVar->GetInt()==Plan.BackbufferDitherBits,TEXT("Renderer refused the requested dither override"));
        }
        bAppliedRendering=true;
    }
    static int32 Frames=0;static TArray<TSharedPtr<FJsonValue>> FrameTimes;
    ++Frames;
    if (Frames>60 && Frames<=120)
    {
        auto R=MakeShared<FJsonObject>();R->SetNumberField(TEXT("frame"),GFrameCounter);
        R->SetNumberField(TEXT("cpu_delta_ms"),DeltaSeconds*1000.);
        R->SetNumberField(TEXT("rhi_gpu_ms"),GDynamicRHI ? FPlatformTime::ToMilliseconds(RHIGetGPUFrameCycles()) : 0.);
        FrameTimes.Add(MakeShared<FJsonValueObject>(R));
    }
    if (Frames<120) return true;
    IFileManager::Get().MakeDirectory(*Destination,true);
    auto CVarValue=[](const TCHAR* Name){const auto* CVar=IConsoleManager::Get().FindConsoleVariable(Name);return CVar ? CVar->GetInt() : -1;};
    const int32 MobileHDR=CVarValue(TEXT("r.MobileHDR"));
    checkf(!Plan.HasRendering || MobileHDR==int32(Plan.MobileHDR),TEXT("Requested Mobile HDR differs from the cooked renderer configuration"));
    TSharedPtr<FJsonObject> Rendering;
    const bool bRHI=GDynamicRHI && !GUsingNullRHI;
    const bool bXR=GEngine->XRSystem.IsValid() && GEngine->StereoRenderingDevice.IsValid() &&
        GEngine->StereoRenderingDevice->IsStereoEnabled() && GEngine->XRSystem->GetHMDDevice() &&
        GEngine->XRSystem->GetHMDDevice()->IsHMDConnected() && FApp::HasVRFocus();
    bool bPassed=bRHI && (!FParse::Param(FCommandLine::Get(),TEXT("CysfRequireXR")) || bXR);
    TArray<TSharedPtr<FJsonValue>> Outputs,Residents,Actors;
    int32 PlanWarmupCaptures=0;
    TSet<FString> SeenMaterials;
    auto AddMaterial=[&](UMaterialInterface* Material)
    {
        if (!Material || SeenMaterials.Contains(Material->GetPathName()))return;
        SeenMaterials.Add(Material->GetPathName());
#if ENGINE_MAJOR_VERSION==5 && ENGINE_MINOR_VERSION>=7
            const FMaterialResource* Resource=Material->GetMaterialResource(GMaxRHIShaderPlatform);
#else
            const FMaterialResource* Resource=Material->GetMaterialResource(GMaxRHIFeatureLevel);
#endif
            const FMaterialShaderMap* Map=Resource ? Resource->GetGameThreadShaderMap() : nullptr;if (!Map) return;
            TMap<FShaderId,TShaderRef<FShader>> Shaders;Map->GetShaderList(Shaders);
            for (const auto& Pair:Shaders)
            {
                const auto Ref=Pair.Value;auto Row=MakeShared<FJsonObject>();
                const auto* Type=Ref.GetType();auto* ShaderResource=Ref.GetResource();
                if (!ShaderResource) continue;
                Row->SetStringField(TEXT("material"),Material->GetPathName());Row->SetStringField(TEXT("shader_type"),Type ? Type->GetName() : TEXT("unresolved_cooked_type"));
                Row->SetBoolField(TEXT("type_resolved"),Type!=nullptr);
                Row->SetNumberField(TEXT("permutation_id"),Pair.Key.PermutationId);
                Row->SetStringField(TEXT("output_hash"),ShaderResource->GetShaderHash(Ref->GetResourceIndex()).ToString());
                Residents.Add(MakeShared<FJsonValueObject>(Row));
            }
    };
    for (TActorIterator<AActor> It(World);It;++It)
    {
        TInlineComponentArray<UMeshComponent*> Meshes;It->GetComponents(Meshes);
        for (auto* Mesh:Meshes)
        {
            auto A=MakeShared<FJsonObject>();A->SetStringField(TEXT("actor"),It->GetPathName());
            A->SetStringField(TEXT("component"),Mesh->GetPathName());A->SetStringField(TEXT("component_class"),Mesh->GetClass()->GetPathName());
            A->SetStringField(TEXT("transform"),Mesh->GetComponentTransform().ToString());
            if (auto* StaticMesh=Cast<UStaticMeshComponent>(Mesh))if (StaticMesh->GetStaticMesh())A->SetStringField(TEXT("mesh"),StaticMesh->GetStaticMesh()->GetPathName());
            Actors.Add(MakeShared<FJsonValueObject>(A));
            for (int32 Slot=0;Slot<Mesh->GetNumMaterials();++Slot)AddMaterial(Mesh->GetMaterial(Slot));
        }
        if (auto* Volume=Cast<APostProcessVolume>(*It))
        {
            auto A=MakeShared<FJsonObject>();A->SetStringField(TEXT("actor"),Volume->GetPathName());
            A->SetStringField(TEXT("component"),Volume->GetPathName());
            A->SetStringField(TEXT("component_class"),Volume->GetClass()->GetPathName());A->SetStringField(TEXT("transform"),Volume->GetTransform().ToString());
            Actors.Add(MakeShared<FJsonValueObject>(A));
            for (const auto& Blendable:Volume->Settings.WeightedBlendables.Array)AddMaterial(Cast<UMaterialInterface>(Blendable.Object));
        }
    }
    Actors.Sort([](const auto& A,const auto& B){return A->AsObject()->GetStringField(TEXT("actor"))+A->AsObject()->GetStringField(TEXT("component")) < B->AsObject()->GetStringField(TEXT("actor"))+B->AsObject()->GetStringField(TEXT("component"));});
    Residents.Sort([](const auto& A,const auto& B){auto Key=[](const auto& Row){return Row->GetStringField(TEXT("material"))+TEXT("|")+Row->GetStringField(TEXT("output_hash"))+TEXT("|")+Row->GetStringField(TEXT("shader_type"))+FString::Printf(TEXT("|%08d"),Row->GetIntegerField(TEXT("permutation_id")));};return Key(A->AsObject())<Key(B->AsObject());});
    bPassed &= Actors.Num()>0 && Residents.Num()>0;
    // Visit every declared extent/sequence once before recording either phase.
    // This settles allocations/caches shared across captures without timing them.
    if (bRHI) for (int32 Phase=-1;Phase<2;++Phase) for (int32 View=0;View<Plan.Cases.Num();++View)
    {
        const auto& Case=Plan.Cases[View];const int32 Width=Case.Width,Height=Case.Height;
        TStrongObjectPtr<UTextureRenderTarget2D> Target(NewObject<UTextureRenderTarget2D>());
        Target->ClearColor=FLinearColor::Black;Target->InitCustomFormat(Width,Height,PF_B8G8R8A8,false);Target->UpdateResourceImmediate(true);
        auto* Camera=World->SpawnActor<AActor>();auto* Capture=NewObject<USceneCaptureComponent2D>(Camera);
        Camera->AddInstanceComponent(Capture);Camera->SetRootComponent(Capture);
        Capture->SetWorldLocation(Case.Location);Capture->SetWorldRotation(Case.Rotation);Capture->FOVAngle=Case.Fov;
        Capture->TextureTarget=Target.Get();Capture->CaptureSource=SCS_FinalColorLDR;
        Capture->bCaptureEveryFrame=false;Capture->bCaptureOnMovement=false;
        // Material blendables require a view state for reusable dynamic instances.
        // Configure it before registration can schedule the first capture.
        Capture->bAlwaysPersistRenderingState=true;
        Capture->RegisterComponent();
        // OnRegister calls UpdateShowFlags: apply capture-specific flags afterwards.
        Capture->ShowFlags.SetTemporalAA(false);Capture->ShowFlags.SetAntiAliasing(false);
        Capture->ShowFlags.SetMotionBlur(false);Capture->ShowFlags.SetEyeAdaptation(false);
        if (Plan.HasRendering){Capture->ShowFlags.SetPostProcessing(Plan.PostProcessing);Capture->ShowFlags.SetTonemapper(Plan.ToneMapper);}
        TSharedPtr<FCysfTemporalReplay,ESPMode::ThreadSafe> Temporal;
        if (Case.TemporalFrameIndex>=0)
            Temporal=FSceneViewExtensions::NewExtension<FCysfTemporalReplay>(Target->GameThread_GetRenderTargetResource(),uint32(Case.TemporalFrameIndex));
        if (!Rendering)
        {
            Rendering=MakeShared<FJsonObject>();Rendering->SetBoolField(TEXT("mobile_hdr"),MobileHDR==1);
            Rendering->SetBoolField(TEXT("post_processing"),Capture->ShowFlags.PostProcessing!=0);Rendering->SetBoolField(TEXT("tone_mapper"),Capture->ShowFlags.Tonemapper!=0);
            auto Flags=MakeShared<FJsonObject>();Flags->SetBoolField(TEXT("anti_aliasing"),Capture->ShowFlags.AntiAliasing!=0);
            Flags->SetBoolField(TEXT("temporal_aa"),Capture->ShowFlags.TemporalAA!=0);Flags->SetBoolField(TEXT("motion_blur"),Capture->ShowFlags.MotionBlur!=0);
            Flags->SetBoolField(TEXT("eye_adaptation"),Capture->ShowFlags.EyeAdaptation!=0);Rendering->SetObjectField(TEXT("capture_show_flags"),Flags);
            Rendering->SetBoolField(TEXT("persistent_view_state"),Capture->bAlwaysPersistRenderingState);
            Rendering->SetNumberField(TEXT("backbuffer_dither_bits"),CVarValue(TEXT("r.BackbufferQuantizationDitheringOverride")));
            Rendering->SetNumberField(TEXT("mobile_shading_path"),CVarValue(TEXT("r.Mobile.ShadingPath")));
            Rendering->SetNumberField(TEXT("mobile_multiview"),CVarValue(TEXT("vr.MobileMultiView")));
            Rendering->SetNumberField(TEXT("feature_level"),int32(GMaxRHIFeatureLevel));Rendering->SetStringField(TEXT("capture_source"),TEXT("final_color_ldr"));
        }
        for (int32 I=0;I<3;++I) {++GFrameCounter;Capture->CaptureScene();FlushRenderingCommands();}
        if (Phase<0)
        {
            for (int32 I=0;I<7;++I) {++GFrameCounter;Capture->CaptureScene();FlushRenderingCommands();}
            PlanWarmupCaptures+=10;
            if (Temporal)
            {
                checkf(Temporal->ViewSetups==10,TEXT("Temporal replay did not configure all plan warmup views"));
                Temporal->Deactivate();
            }
            World->DestroyActor(Camera);FlushRenderingCommands();continue;
        }
        TArray<TSharedPtr<FJsonValue>> Samples;
        for (int32 I=0;I<7;++I)
        {
            FRenderQueryRHIRef BeginQuery,EndQuery;uint64 Begin=0,End=0;bool bValid=false;
            ENQUEUE_RENDER_COMMAND(CysfQuestBegin)([&BeginQuery](FRHICommandListImmediate& Cmd)
            {BeginQuery=RHICreateRenderQuery(RQT_AbsoluteTime);Cmd.EndRenderQuery(BeginQuery);});
            ++GFrameCounter;Capture->CaptureScene();
            ENQUEUE_RENDER_COMMAND(CysfQuestEnd)([&](FRHICommandListImmediate& Cmd)
            {
                EndQuery=RHICreateRenderQuery(RQT_AbsoluteTime);Cmd.EndRenderQuery(EndQuery);
                Cmd.SubmitCommandsAndFlushGPU();Cmd.BlockUntilGPUIdle();
                bValid=RHIGetRenderQueryResult(BeginQuery,Begin,true) && RHIGetRenderQueryResult(EndQuery,End,true);
            });
            FlushRenderingCommands();bPassed &= bValid && End>Begin;
            Samples.Add(MakeShared<FJsonValueNumber>(bValid && End>Begin ? double(End-Begin) : 0.));
        }
        TArray<FColor> Pixels;const bool bRead=Target->GameThread_GetRenderTargetResource()->ReadPixels(Pixels) && Pixels.Num()==Width*Height;
        const FString File=FString::Printf(TEXT("%s-view-%d.bgra8"),Phase ? TEXT("repeat") : TEXT("reference"),View);
        const bool bSaved=bRead && FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Pixels.GetData()),Pixels.Num()*sizeof(FColor)),*(Destination/File));
        auto Row=MakeShared<FJsonObject>();Row->SetStringField(TEXT("phase"),Phase ? TEXT("repeat") : TEXT("reference"));
        Row->SetNumberField(TEXT("view"),View);Row->SetNumberField(TEXT("width"),Width);Row->SetNumberField(TEXT("height"),Height);
        if (Plan.Json.IsValid())Row->SetStringField(TEXT("id"),Case.Id);
        if (Temporal)
        {
            checkf(Temporal->ViewSetups==10,TEXT("Temporal replay did not configure all capture views"));
            auto Replay=MakeShared<FJsonObject>();Replay->SetNumberField(TEXT("frame_index"),Temporal->FrameIndex);
            Replay->SetNumberField(TEXT("output_frame_index"),Temporal->OutputFrameIndex);Replay->SetNumberField(TEXT("view_setups"),Temporal->ViewSetups);
            Row->SetObjectField(TEXT("temporal_replay"),Replay);
            Temporal->Deactivate();
        }
        Row->SetStringField(TEXT("file"),File);Row->SetBoolField(TEXT("saved"),bSaved);Row->SetArrayField(TEXT("samples_us"),Samples);
        Outputs.Add(MakeShared<FJsonValueObject>(Row));bPassed &= bSaved;
        World->DestroyActor(Camera);FlushRenderingCommands();
    }
    auto Result=QuestHardware();Result->SetNumberField(TEXT("schemaVersion"),1);Result->SetStringField(TEXT("workload_id"),TEXT("unreal_android_scene_v1"));
    Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString());Result->SetStringField(TEXT("map"),World->GetOutermost()->GetName());
    Result->SetStringField(TEXT("backend"),bRHI ? GDynamicRHI->GetName() : TEXT("none"));Result->SetBoolField(TEXT("real_rhi"),bRHI);
    Result->SetStringField(TEXT("shader_format"),LegacyShaderPlatformToShaderFormat(GMaxRHIShaderPlatform).ToString());
    Result->SetBoolField(TEXT("requires_cooked_data"),FPlatformProperties::RequiresCookedData());
    Result->SetBoolField(TEXT("xr_active"),bXR);Result->SetBoolField(TEXT("vr_focus"),FApp::HasVRFocus());
    Result->SetStringField(TEXT("xr_runtime_version"),GEngine->XRSystem.IsValid() ? GEngine->XRSystem->GetVersionString() : TEXT("unavailable"));
    Result->SetObjectField(TEXT("runtime_override"),CysfRuntimeOverrideReport());
    if (Rendering)
    {
        auto Policy=MakeShared<FJsonObject>();Policy->SetNumberField(TEXT("plan_warmup_cycles"),1);
        Policy->SetNumberField(TEXT("plan_warmup_captures"),PlanWarmupCaptures);
        Policy->SetNumberField(TEXT("per_case_warmup"),3);Policy->SetNumberField(TEXT("per_case_repetitions"),7);
        Rendering->SetObjectField(TEXT("capture_policy"),Policy);Result->SetObjectField(TEXT("rendering_configuration"),Rendering.ToSharedRef());
    }
    if (Plan.Json.IsValid()){Result->SetObjectField(TEXT("scene_plan"),Plan.Json.ToSharedRef());Result->SetStringField(TEXT("scene_plan_sha256"),Plan.SHA256);}
    Result->SetBoolField(TEXT("passed"),bPassed);Result->SetArrayField(TEXT("outputs"),Outputs);Result->SetArrayField(TEXT("residents"),Residents);
    Result->SetArrayField(TEXT("actors"),Actors);Result->SetArrayField(TEXT("frame_times"),FrameTimes);
    Result->SetNumberField(TEXT("warmup_frames"),120);Result->SetStringField(TEXT("timing_scope"),TEXT("SceneCapture submission including clear; readback/ADB excluded; compositor work outside the process is not isolated"));
    FString Text;FJsonSerializer::Serialize(Result,TJsonWriterFactory<>::Create(&Text));
    const bool bSaved=FFileHelper::SaveStringToFile(Text,*(Destination/TEXT("scene-readbacks.json.pending")),FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM) &&
        IFileManager::Get().Move(*(Destination/TEXT("scene-readbacks.json")),*(Destination/TEXT("scene-readbacks.json.pending")),false,true);
    FPlatformMisc::RequestExitWithStatus(false,bPassed && bSaved ? 0 : 1);return false;
}
