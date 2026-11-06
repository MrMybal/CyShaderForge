#include "CyShaderForgeBridge.h"
#include "CyShaderForgeCompat.h"
#include "CyShaderForgeMaterialInputs.h"
#include "CyShaderForgeTextureFixture.h"
#include "Engine/Texture2D.h"
#include "CommonRenderResources.h"
#include "Dom/JsonObject.h"
#include "DynamicRHI.h"
#include "HAL/FileManager.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformMisc.h"
#include "Math/Float16Color.h"
#include "Materials/Material.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialRenderProxy.h"
#include "MaterialShaderPrecompileMode.h"
#include "MaterialShared.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Modules/ModuleManager.h"
#include "PipelineStateCache.h"
#include "RenderingThread.h"
#include "RHIShaderPlatform.h"
#include "RHIStaticStates.h"
#include "UObject/StrongObjectPtr.h"

namespace CyShaderForge
{
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    FString HashFile(const FString&);

    bool ValidateRaster(const FString& Capture, const FString& Candidate, const FString& Artifact,
        const FString& Compilation, const FString& Destination, FString& Error)
    {
        if (!GDynamicRHI || GUsingNullRHI) { Error = TEXT("Raster validation requires a real RHI"); return false; }
        if (IFileManager::Get().DirectoryExists(*Destination)) { Error = TEXT("Choose a new validation directory"); return false; }
        const auto Manifest = ReadJson(Capture / TEXT("capture.json")); const auto Receipt = ReadJson(Compilation);
        if (!Manifest || !Receipt) { Error = TEXT("Capture or compiler receipt missing"); return false; }
        const auto Selection = Manifest->GetObjectField(TEXT("selection"));
        const FString Type = Selection->GetStringField(TEXT("shader_type"));
        const bool bVertex = Type == TEXT("FCysfRasterVS"), bArray=Type==TEXT("FCysfMaterialArrayPS"), bTrilinear=Type==TEXT("FCysfMaterialTrilinearPS"), bMipped=Type==TEXT("FCysfMaterialMipPS") || bTrilinear, bTextured=Type==TEXT("FCysfMaterialTexturePS") || bMipped || bArray, bMaterial = Type == TEXT("FCysfMaterialPreviewPS") || bTextured;
        if ((!bVertex && !bMaterial && Type != TEXT("FCysfRasterPS")) ||
            Selection->GetStringField(TEXT("family")) != (bMaterial ? TEXT("material") : TEXT("global")) ||
            Selection->GetStringField(TEXT("stage")) != (bVertex ? TEXT("vertex") : TEXT("pixel")) ||
            Selection->GetStringField(TEXT("entry")) != (bVertex ? TEXT("MainVS") : TEXT("MainPS")) ||
            Selection->GetIntegerField(TEXT("permutation_id")) != 0)
        { Error = TEXT("Raster adapter requires a controlled plugin shader, stage and permutation"); return false; }
        if (Manifest->GetStringField(TEXT("engine_version")) != FEngineVersion::Current().ToString() ||
            Receipt->GetStringField(TEXT("engine_version")) != FEngineVersion::Current().ToString() ||
            ShaderFormatToLegacyShaderPlatform(FName(*Selection->GetStringField(TEXT("shader_format")))) != GMaxRHIShaderPlatform)
        { Error = TEXT("Raster validation engine build/RHI differs from capture"); return false; }
        for (const auto& File : Manifest->GetObjectField(TEXT("files"))->Values)
        {
            if (FString(*File.Key).Contains(TEXT("..")) || FString(*File.Key).Contains(TEXT(":")) || FString(*File.Key).StartsWith(TEXT("/")) || HashFile(Capture / FString(*File.Key)) != File.Value->AsString())
            { Error = TEXT("Raster capture hash/path mismatch"); return false; }
        }
        FString Encoding;
        if (!Receipt->TryGetStringField(TEXT("artifact_encoding"), Encoding) || Encoding != TEXT("uncompressed_rhi_shader_code_v1") ||
            !Receipt->GetBoolField(TEXT("compiled")) || Receipt->GetStringField(TEXT("context_id")) != Manifest->GetStringField(TEXT("context_id")) ||
            Receipt->GetStringField(TEXT("candidate_sha256")) != HashFile(Candidate) || Receipt->GetStringField(TEXT("artifact_sha256")) != HashFile(Artifact))
        { Error = TEXT("Raster code identity or encoding differs from compilation"); return false; }
        const auto Bindings = Receipt->GetObjectField(TEXT("bindings"));
        if ((!bMaterial && !Bindings->Values.IsEmpty()) || (bMaterial && (Bindings->Values.Num()!=(bMipped ? 4 : bTextured ? 3 : 1) || !Bindings->HasTypedField<EJson::Object>(TEXT("Material")))))
        { Error = TEXT("Controlled globals require no bindings; Material requires its declared uniform and coordinate bindings"); return false; }
        UMaterial* Material = nullptr; uint32 MaterialLayout = 0; uint16 MaterialSlot = 0; auto MaterialState=MakeShared<FJsonObject>();
        bool bParameterized=false; TArray<FMaterialInput> Inputs;
        TArray<FTextureInput> TextureInputs; TMap<FString,FTextureResource> TextureResources;
        uint16 ExtentBase=0, TransformBase=0, GridBase=0;
        if (bTextured)
        {
            TArray<FString> Keys={TEXT("CysfInvExtent"),TEXT("CysfUVTransform")}; if (bMipped) Keys.Add(TEXT("CysfSampleGrid"));
            for (const FString& Key:Keys)
            {
                if (!Bindings->HasTypedField<EJson::Object>(Key)) { Error=TEXT("Textured Material requires extent and UV transform bindings"); return false; }
                const auto B=Bindings->GetObjectField(Key);
                if (B->GetIntegerField(TEXT("type"))!=0 || B->GetIntegerField(TEXT("buffer"))!=0 || B->GetIntegerField(TEXT("size"))!=(Key==TEXT("CysfInvExtent") ? 8 : 16) || B->GetIntegerField(TEXT("base"))<0 || B->GetIntegerField(TEXT("base"))>240)
                { Error=TEXT("Unexpected texture coordinate binding layout"); return false; }
                if (Key==TEXT("CysfInvExtent")) ExtentBase=uint16(B->GetIntegerField(TEXT("base"))); else if (Key==TEXT("CysfUVTransform")) TransformBase=uint16(B->GetIntegerField(TEXT("base"))); else GridBase=uint16(B->GetIntegerField(TEXT("base")));
            }
        }
        if (bMaterial)
        {
            if (!Manifest->HasTypedField<EJson::Object>(TEXT("material_context")) || !Manifest->HasTypedField<EJson::Object>(TEXT("uniform_buffer_layouts")))
            { Error = TEXT("Material replay requires a new material_fixture capture with asset and uniform layout identity"); return false; }
            const auto State = Manifest->GetObjectField(TEXT("material_context")); const FString Asset = State->GetStringField(TEXT("asset_path"));
            const FString AssetFile = FPackageName::LongPackageNameToFilename(Asset,FPackageName::GetAssetPackageExtension());
            bParameterized=Asset==TEXT("/Game/CysfDemo/M_Parameterized");
            if ((bParameterized || bTextured) && FString(GDynamicRHI->GetName())!=TEXT("D3D12"))
            { Error=TEXT("Parameterized Material float16 conversion oracle currently requires Direct3D12"); return false; }
            if ((bTextured ? Asset!=(bArray ? TEXT("/Game/CysfDemo/M_ArrayTextured") : bTrilinear ? TEXT("/Game/CysfDemo/M_Trilinear") : bMipped ? TEXT("/Game/CysfDemo/M_MipTextured") : TEXT("/Game/CysfDemo/M_Textured")) : !bParameterized && Asset != TEXT("/Game/CysfDemo/M_Controlled")) || HashFile(AssetFile)!=State->GetStringField(TEXT("asset_sha256")))
            { Error = TEXT("Controlled material asset changed since capture"); return false; }
            if (bParameterized && !ReadMaterialInputs(State,Inputs,Error)) return false;
            if (bTextured && (!ReadTextureInputs(State,TextureInputs,Error) || !LoadTextureResources(State,Capture,TextureResources,Error))) return false;
            if (auto* Dump=IConsoleManager::Get().FindConsoleVariable(TEXT("r.DumpShaderDebugInfo"))) Dump->Set(1,ECVF_SetByCode);
            Material = LoadObject<UMaterial>(nullptr,*Asset);
            if (!Material) { Error = TEXT("Controlled material asset missing"); return false; }
            Material->ForceRecompileForRendering(EMaterialShaderPrecompileMode::Synchronous); FlushRenderingCommands();
            auto* Resource = ActiveMaterialResource(Material);
            if (Resource)
            {
                Resource->CacheGivenTypes(GMaxRHIShaderPlatform,{nullptr},{nullptr},{FShaderType::GetShaderTypeByName(*Type)});
                Resource->FinishCompilation(); FlushRenderingCommands();
            }
            const auto* Map = Resource ? Resource->GetGameThreadShaderMap() : nullptr;
            const auto Shader = Map ? Map->GetShader(FShaderType::GetShaderTypeByName(*Type),0) : TShaderRef<FShader>();
            if (!Shader.IsValid() || Shader->GetOutputHash().ToString()!=State->GetStringField(TEXT("shader_output_hash")))
            { Error = FString::Printf(TEXT("Live material shader differs from captured context: expected %s, actual %s"),*State->GetStringField(TEXT("shader_output_hash")),Shader.IsValid() ? *Shader->GetOutputHash().ToString() : TEXT("missing")); return false; }
            MaterialLayout = uint32(Manifest->GetObjectField(TEXT("uniform_buffer_layouts"))->GetNumberField(TEXT("Material")));
            const auto Binding = Bindings->GetObjectField(TEXT("Material"));
            if (Binding->GetIntegerField(TEXT("type"))!=1 || Binding->GetIntegerField(TEXT("base"))!=0 || Binding->GetIntegerField(TEXT("buffer"))<0 || Binding->GetIntegerField(TEXT("buffer"))>(bTextured ? 15 : 0))
            { Error = TEXT("Unsupported controlled Material uniform buffer binding"); return false; }
            MaterialSlot=uint16(Binding->GetIntegerField(TEXT("buffer")));
            MaterialState->Values=State->Values; MaterialState->SetNumberField(TEXT("uniform_buffer_layout_hash"),MaterialLayout);
        }
        TStrongObjectPtr<UMaterial> KeepMaterial(Material);
        TStrongObjectPtr<UMaterialInstanceDynamic> Instance((bParameterized || bTextured) ? UMaterialInstanceDynamic::Create(Material,nullptr) : nullptr);
        if ((bParameterized || bTextured) && !Instance) { Error=TEXT("Could not create controlled dynamic material instance"); return false; }
        TArray<TStrongObjectPtr<UTexture>> KeepTextures;
        for (const auto& Pair:TextureResources) KeepTextures.Emplace(Pair.Value.Asset);
        UMaterialInterface* MaterialInterface=Instance ? static_cast<UMaterialInterface*>(Instance.Get()) : static_cast<UMaterialInterface*>(Material);
        IFileManager::Get().MakeDirectory(*Destination, true);
        const FString CompanionType = bVertex ? TEXT("FCysfRasterPS") : TEXT("FCysfRasterVS");
        const FString CompanionRoot = Destination / TEXT("companion");
        if (!ExportGlobal(CompanionType, 0, CompanionRoot / TEXT("capture"), Error, Selection->GetStringField(TEXT("shader_format"))) ||
            !CompileCapture(CompanionRoot / TEXT("capture"), CompanionRoot / TEXT("capture/source.hlsl"), CompanionRoot / TEXT("compiled"), Error)) return false;
        const auto CompanionReceipt = ReadJson(CompanionRoot / TEXT("compiled/compilation.json"));
        if (!CompanionReceipt || !CompanionReceipt->GetBoolField(TEXT("compiled")) || !CompanionReceipt->GetObjectField(TEXT("bindings"))->Values.IsEmpty())
        { Error = TEXT("Controlled companion did not compile without bindings"); return false; }
        TArray<uint8> Code, CompanionCode;
        if (!FFileHelper::LoadFileToArray(Code, *Artifact) || !FFileHelper::LoadFileToArray(CompanionCode, *(CompanionRoot / TEXT("compiled/shader.uebin"))))
        { Error = TEXT("Raster executable missing"); return false; }
        FCompiledShaderHash Hash, CompanionHash; Hash.FromString(Receipt->GetStringField(TEXT("output_hash")));
        CompanionHash.FromString(CompanionReceipt->GetStringField(TEXT("output_hash")));
        constexpr double Tolerance = 0.0001;
        TArray<TSharedPtr<FJsonValue>> Cases; bool bAllPassed = true;
        if (bTextured) Inputs.SetNum(TextureInputs.Num()); else if (!bParameterized) Inputs.Add(FMaterialInput{});
        for (int32 InputIndex=0;InputIndex<Inputs.Num();++InputIndex)
        {
        const FMaterialInput& Input=Inputs[InputIndex]; FTextureInput TextureInput; const FTextureResource* TextureResource=nullptr;
        if (bTextured)
        {
            TextureInput=TextureInputs[InputIndex]; TextureResource=&TextureResources.FindChecked(TextureInput.Texture);
            Instance->SetTextureParameterValue(TEXT("CysfTexture"),TextureResource->Asset); Instance->SetScalarParameterValue(TEXT("CysfGain"),TextureInput.Gain); if (bArray) Instance->SetScalarParameterValue(TEXT("CysfLayer"),TextureInput.Layer); if (bMipped) Instance->SetScalarParameterValue(TEXT("CysfMip"),TextureInput.Lod); FlushRenderingCommands();
        }
        else if (Instance)
        {
            Instance->SetVectorParameterValue(TEXT("CysfColor"),Input.Color);
            Instance->SetScalarParameterValue(TEXT("CysfGain"),Input.Gain);
            Instance->SetVectorParameterValue(TEXT("CysfBias"),Input.Bias);
            FlushRenderingCommands();
        }
        for (const FIntPoint Size : {FIntPoint(1,1), FIntPoint(2,3), FIntPoint(7,5), FIntPoint(16,16), FIntPoint(31,17)})
        {
            TArray<FLinearColor> Actual; FString RenderError;
            ENQUEUE_RENDER_COMMAND(CysfRasterReplay)([&Code, &CompanionCode, Hash, CompanionHash, bVertex, bTextured, bMipped, bTrilinear, TextureInput, TextureResource, ExtentBase, TransformBase, GridBase, Material, MaterialInterface, MaterialLayout, MaterialSlot, Size, &Actual, &RenderError](FRHICommandListImmediate& Cmd)
            {
                FUniformExpressionCache MaterialCache;
                if (Material)
                {
                    const auto* Resource = ActiveMaterialResource(Material); const auto* Proxy = MaterialInterface->GetRenderProxy();
                    FMaterialRenderContext Context(Proxy,*Resource,false); Proxy->EvaluateUniformExpressions(Cmd,MaterialCache,Context);
                    if (!MaterialCache.UniformBuffer) { RenderError=TEXT("Material uniform evaluation returned no buffer"); return; }
                    const auto& Layout=MaterialCache.UniformBuffer->GetLayout();
                    bool bUnsupported = false;
                    int32 Textures=0;
                    for (const auto& BoundEntry : Layout.Resources)
                    { Textures+=BoundEntry.MemberType==UBMT_TEXTURE; bUnsupported |= BoundEntry.MemberType != UBMT_SAMPLER && !(bTextured && BoundEntry.MemberType==UBMT_TEXTURE); }
                    if (bTextured)
                    {
                        const UTexture* Bound=nullptr;
                        if (Textures!=1 || !Proxy->GetTextureValue(FHashedMaterialParameterInfo(TEXT("CysfTexture")),&Bound,Context) || Bound!=TextureResource->Asset)
                        { RenderError=TEXT("Material texture binding differs from declared case"); return; }
                    }
                    if (Layout.GetHash()!=MaterialLayout || bUnsupported)
                    { RenderError=FString::Printf(TEXT("Material uniform layout mismatch or unsupported resources: expected %u, actual %u, resources %d"),MaterialLayout,Layout.GetHash(),Layout.Resources.Num()); return; }
                }
                const FVertexShaderRHIRef VS = RHICreateVertexShader(bVertex ? Code : CompanionCode, bVertex ? Hash : CompanionHash);
                const FPixelShaderRHIRef PS = RHICreatePixelShader(bVertex ? CompanionCode : Code, bVertex ? CompanionHash : Hash);
                if (!VS || !PS) return;
                const FTextureRHIRef Target = Cmd.CreateTexture(FRHITextureCreateDesc::Create2D(TEXT("CysfRasterOutput"), Size.X, Size.Y, PF_FloatRGBA)
                    .SetFlags(ETextureCreateFlags::RenderTargetable | ETextureCreateFlags::ShaderResource)
                    .SetClearValue(FClearValueBinding::Transparent).SetInitialState(ERHIAccess::RTV));
                FRHIRenderPassInfo Pass(Target, ERenderTargetActions::Clear_Store); Cmd.BeginRenderPass(Pass, TEXT("CyShaderForge raster correctness"));
                FGraphicsPipelineStateInitializer Pipeline; Cmd.ApplyCachedRenderTargets(Pipeline);
                Pipeline.BlendState = TStaticBlendState<>::GetRHI(); Pipeline.RasterizerState = TStaticRasterizerState<FM_Solid, CM_None>::GetRHI();
                Pipeline.DepthStencilState = TStaticDepthStencilState<false, CF_Always>::GetRHI(); Pipeline.PrimitiveType = PT_TriangleList;
                Pipeline.BoundShaderState.VertexDeclarationRHI = GEmptyVertexDeclaration.VertexDeclarationRHI;
                Pipeline.BoundShaderState.VertexShaderRHI = VS; Pipeline.BoundShaderState.PixelShaderRHI = PS;
                SetGraphicsPipelineState(Cmd, Pipeline, 0);
                if (Material)
                {
                    auto& Parameters=Cmd.GetScratchShaderParameters(); Parameters.SetShaderUniformBuffer(MaterialSlot,MaterialCache.UniformBuffer);
                    if (bTextured)
                    {
                        const FVector2f InvExtent(1.0f/float(Size.X),1.0f/float(Size.Y)); const FVector4f Transform(TextureInput.Scale.X,TextureInput.Scale.Y,TextureInput.Offset.X,TextureInput.Offset.Y);
                        Parameters.SetShaderParameter(0,ExtentBase,8,&InvExtent); Parameters.SetShaderParameter(0,TransformBase,16,&Transform);
                        if (bMipped) { const int32 GridMip=FMath::Min(FMath::FloorToInt(TextureInput.Lod)+(bTrilinear ? 1 : 0),TextureResource->Mips-1),GridScale=bTrilinear ? 4 : 16; const float W=FMath::Max(1,TextureResource->Width>>GridMip)*GridScale,H=FMath::Max(1,TextureResource->Height>>GridMip)*GridScale; const FVector4f Grid(W,H,1/W,1/H); Parameters.SetShaderParameter(0,GridBase,16,&Grid); }
                    }
                    Cmd.SetBatchedShaderParameters(PS,Parameters);
                }
                Cmd.SetViewport(0, 0, 0, Size.X, Size.Y, 1); Cmd.DrawPrimitive(0, 1, 1); Cmd.EndRenderPass();
                Cmd.Transition(FRHITransitionInfo(Target, ERHIAccess::RTV, ERHIAccess::CopySrc));
                Cmd.SubmitCommandsAndFlushGPU(); Cmd.BlockUntilGPUIdle();
                TArray<FFloat16Color> Pixels; Cmd.ReadSurfaceFloatData(Target, FIntRect(0,0,Size.X,Size.Y), Pixels, CubeFace_PosX, 0, 0);
                for (const FFloat16Color& Pixel : Pixels) Actual.Add(FLinearColor(Pixel));
            });
            FlushRenderingCommands();
            if (Actual.Num() != Size.X * Size.Y) { Error = RenderError.IsEmpty() ? TEXT("Incomplete raster readback") : RenderError; return false; }
            uint32 Failures = 0, NonFinite = 0; double MaxError = 0; TArray<TSharedPtr<FJsonValue>> First;
            for (int32 Index = 0; Index < Actual.Num(); ++Index)
            {
                const FLinearColor Expected = bTextured ? TextureResource->Expected(TextureInput,Index%Size.X,Index/Size.X,Size) : bParameterized ? Input.Expected() : bMaterial ? FLinearColor(0.25f,0.5f,0.75f,1.0f) :
                    FLinearColor(((Index % Size.X) % 8 + 1) / 16.0f, ((Index / Size.X) % 8 + 1) / 16.0f, 0.75f, 1.0f);
                bool bDifferent = false; TArray<TSharedPtr<FJsonValue>> Values, ExpectedValues;
                for (int32 Channel = 0; Channel < 4; ++Channel)
                {
                    const double Value = Actual[Index].Component(Channel), Reference = Expected.Component(Channel);
                    ExpectedValues.Add(MakeShared<FJsonValueNumber>(Reference));
                    if (!FMath::IsFinite(Value)) { ++NonFinite; bDifferent = true; Values.Add(MakeShared<FJsonValueString>(TEXT("non-finite"))); }
                    else { const double Difference = FMath::Abs(Value - Reference); MaxError = FMath::Max(MaxError, Difference); bDifferent |= Difference > Tolerance; Values.Add(MakeShared<FJsonValueNumber>(Value)); }
                }
                if (bDifferent)
                {
                    ++Failures;
                    if (First.Num() < 8)
                    {
                        auto Mismatch = MakeShared<FJsonObject>(); Mismatch->SetNumberField(TEXT("index"), Index);
                        Mismatch->SetArrayField(TEXT("actual"), Values); Mismatch->SetArrayField(TEXT("expected"), ExpectedValues); First.Add(MakeShared<FJsonValueObject>(Mismatch));
                    }
                }
            }
            const FString Id = (bTextured ? TextureInput.Id+TEXT("-") : bParameterized ? Input.Id+TEXT("-") : FString())+FString::Printf(TEXT("image-%dx%d"), Size.X, Size.Y), File = Id + TEXT(".rgba32f");
            if (!FFileHelper::SaveArrayToFile(TConstArrayView<uint8>(reinterpret_cast<const uint8*>(Actual.GetData()), Actual.Num()*sizeof(FLinearColor)), *(Destination / File)))
            { Error = TEXT("Could not save raster readback"); return false; }
            auto Case = MakeShared<FJsonObject>(); Case->SetStringField(TEXT("id"), Id); Case->SetNumberField(TEXT("width"), Size.X); Case->SetNumberField(TEXT("height"), Size.Y);
            if (bParameterized) { Case->SetStringField(TEXT("input_id"),Input.Id); Case->SetObjectField(TEXT("parameters"),Input.Json()); }
            if (bTextured) { Case->SetStringField(TEXT("input_id"),TextureInput.Id); Case->SetObjectField(TEXT("parameters"),TextureInput.Json()); }
            Case->SetNumberField(TEXT("failed_elements"), Failures); Case->SetNumberField(TEXT("non_finite_elements"), NonFinite);
            Case->SetField(TEXT("max_absolute_error"), NonFinite ? TSharedPtr<FJsonValue>(MakeShared<FJsonValueNull>()) : TSharedPtr<FJsonValue>(MakeShared<FJsonValueNumber>(MaxError)));
            Case->SetBoolField(TEXT("passed"), Failures==0); Case->SetArrayField(TEXT("first_mismatches"), First);
            Case->SetStringField(TEXT("output"), File); Case->SetStringField(TEXT("sha256"), HashFile(Destination / File)); Cases.Add(MakeShared<FJsonValueObject>(Case)); bAllPassed &= Failures==0;
        }
        }
        auto Companion = MakeShared<FJsonObject>(); Companion->SetStringField(TEXT("shader_type"), CompanionType);
        Companion->SetStringField(TEXT("capture"), TEXT("companion/capture/capture.json")); Companion->SetStringField(TEXT("compilation"), TEXT("companion/compiled/compilation.json"));
        Companion->SetStringField(TEXT("artifact"), TEXT("companion/compiled/shader.uebin")); Companion->SetStringField(TEXT("artifact_sha256"), HashFile(CompanionRoot / TEXT("compiled/shader.uebin")));
        auto Files = MakeShared<FJsonObject>(); TArray<FString> Names; IFileManager::Get().FindFilesRecursive(Names, *CompanionRoot, TEXT("*"), true, false);
        for (const FString& Name : Names) { FString Relative=Name; FPaths::MakePathRelativeTo(Relative, *(Destination+TEXT("/"))); Files->SetStringField(Relative,HashFile(Name)); }
        Companion->SetObjectField(TEXT("files"), Files);
        auto Hardware = MakeShared<FJsonObject>(); Hardware->SetStringField(TEXT("name"),GRHIAdapterName); Hardware->SetNumberField(TEXT("vendor_id"),GRHIVendorId); Hardware->SetNumberField(TEXT("device_id"),GRHIDeviceId);
        Hardware->SetStringField(TEXT("driver_version"),GRHIAdapterInternalDriverVersion); Hardware->SetStringField(TEXT("user_driver_version"),GRHIAdapterUserDriverVersion); Hardware->SetStringField(TEXT("driver_date"),GRHIAdapterDriverDate);
        auto Result=MakeShared<FJsonObject>(); Result->SetNumberField(TEXT("schemaVersion"),1);
        Result->SetStringField(TEXT("workload_id"),bVertex ? TEXT("controlled_vertex_v1") : bArray ? TEXT("controlled_material_array_v1") : bTrilinear ? TEXT("controlled_material_trilinear_v1") : bMipped ? TEXT("controlled_material_mips_v1") : bTextured ? TEXT("controlled_material_texture_v1") : bParameterized ? TEXT("controlled_material_parameters_v1") : bMaterial ? TEXT("controlled_material_v1") : TEXT("controlled_pixel_v1"));
        Result->SetArrayField(TEXT("cases"),Cases); Result->SetArrayField(TEXT("companions"),{MakeShared<FJsonValueObject>(Companion)});
        Result->SetBoolField(TEXT("outputs_validated"),bAllPassed); Result->SetBoolField(TEXT("benchmarked"),false);
        Result->SetStringField(TEXT("engine_version"),FEngineVersion::Current().ToString()); Result->SetObjectField(TEXT("hardware"),Hardware);
        Result->SetStringField(TEXT("backend"),GDynamicRHI->GetName()); Result->SetStringField(TEXT("os"),FPlatformMisc::GetOSVersion());
        Result->SetStringField(TEXT("plugin_sha256"),HashFile(FModuleManager::Get().GetModuleFilename(TEXT("CyShaderForge"))));
        for (const FString& Key : {FString(TEXT("context_id")),FString(TEXT("candidate_sha256")),FString(TEXT("artifact_sha256"))}) Result->SetStringField(Key,Receipt->GetStringField(Key));
        Result->SetNumberField(TEXT("absolute_tolerance"),Tolerance); Result->SetStringField(TEXT("render_target_format"),TEXT("rgba16f")); Result->SetStringField(TEXT("readback_format"),TEXT("rgba32f_le"));
        if (bParameterized || bTextured) Result->SetStringField(TEXT("oracle_quantization"),TEXT("d3d_float32_to_float16_rtz"));
        Result->SetStringField(TEXT("conditions"),TEXT("Isolated commandlet; full-screen triangle, no vertex buffer, cull none, depth off, blend off, one RGBA16F target, one sample; clocks/power/external load uncontrolled"));
        if (bMaterial) Result->SetObjectField(TEXT("material_state"),MaterialState);
        Result->SetStringField(TEXT("scope"),bArray ? TEXT("Controlled point Texture2DArray material, integer layer, mip zero, wrap/clamp; no general scene or cook authorization") : bTrilinear ? TEXT("Controlled trilinear Texture2D material, explicit LOD multiples of 1/16, coarse-mip grid4 UV, wrap/clamp; no general scene or cook authorization") : bMipped ? TEXT("Controlled bilinear Texture2D material, explicit integer mip, grid16 UV, wrap/clamp; no general scene or cook authorization") : bTextured ? TEXT("Controlled unlit point-sampled linear Texture2D material, explicit mip zero, wrap/clamp, dynamic texture and gain; no general scene or cook authorization") : bParameterized ? TEXT("Controlled linear emissive graph with dynamic scalar/vector parameters only; no textures, general renderer scene or cook authorization") : bMaterial ? TEXT("Controlled unlit constant emissive material through FCysfMaterialPreviewPS only; no general renderer scene or cook authorization") : TEXT("Controlled resource-free global raster shader only; no general scene or cook authorization"));
        return WriteJson(Destination / TEXT("validation.json"),Result);
    }
}
