#include "CyShaderForgeArrayFixture.h"
#include "Engine/Texture2DArray.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "RenderingThread.h"
#include "UObject/Package.h"
#include "UObject/SavePackage.h"

namespace CyShaderForge
{
    FString HashFile(const FString&);
    TSharedRef<FJsonObject> DefaultArrayInputs()
    {
        TArray<FTextureInput> Inputs={
            {TEXT("base"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1},
            {TEXT("middle"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1},
            {TEXT("last"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1},
            {TEXT("wrap"),TEXT("a"),FVector2f(2,-1),FVector2f(-.25f,1.25f),.5f},
            {TEXT("swap"),TEXT("b"),FVector2f(1,1),FVector2f(0,0),1},
            {TEXT("clamp"),TEXT("b"),FVector2f(2,-1),FVector2f(-.25f,1.25f),2},
            {TEXT("zero"),TEXT("b"),FVector2f(1,1),FVector2f(0,0),0},
            {TEXT("negative"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),-1}};
        const int32 Layers[]={0,1,2,2,1,0,1,1}; TArray<TSharedPtr<FJsonValue>> Cases;
        for (int32 I=0;I<Inputs.Num();++I) { Inputs[I].Array=true; Inputs[I].Layer=Layers[I]; Cases.Add(MakeShared<FJsonValueObject>(Inputs[I].Json())); }
        auto R=MakeShared<FJsonObject>(); R->SetNumberField(TEXT("schemaVersion"),1); R->SetStringField(TEXT("oracle"),TEXT("point_array_emissive_v1")); R->SetArrayField(TEXT("cases"),Cases); return R;
    }
    bool PrepareArrayAssets(const FString& Destination,TArray<TSharedPtr<FJsonValue>>& Dependencies,UTexture*& Default,FString& Error)
    {
        for (int32 Which=0;Which<2;++Which)
        {
            const FString Key=Which==0 ? TEXT("a") : TEXT("b"),Name=Which==0 ? TEXT("T_CysfArrayA") : TEXT("T_CysfArrayB"),AssetPath=TEXT("/Game/CysfDemo/")+Name;
            const int32 W=Which==0 ? 4 : 3,H=Which==0 ? 4 : 2,Layers=Which==0 ? 3 : 2;
            auto* Texture=LoadObject<UTexture2DArray>(nullptr,*AssetPath);
            if (!Texture)
            {
                UPackage* Package=CreatePackage(*AssetPath); Texture=NewObject<UTexture2DArray>(Package,*Name,RF_Public|RF_Standalone);
                TArray<FFloat16Color> Pixels;
                for (int32 L=0;L<Layers;++L) for (int32 Y=0;Y<H;++Y) for (int32 X=0;X<W;++X)
                    Pixels.Add(FFloat16Color(FLinearColor((X+1)*.25f+L*2+Which*.5f,(Y+1)*.125f+L*.5f,((X+Y)%4+1)*.25f+L,1)));
                Texture->Source.Init(W,H,Layers,1,TSF_RGBA16F,reinterpret_cast<const uint8*>(Pixels.GetData()));
                Texture->bSourceGeneratedFromSourceTexturesArray=false; Texture->SRGB=false; Texture->CompressionSettings=TC_HDR;
                Texture->MipGenSettings=TMGS_NoMipmaps; Texture->NeverStream=true; Texture->Filter=TF_Nearest;
                Texture->AddressX=Texture->AddressY=Which==0 ? TA_Wrap : TA_Clamp; Texture->AddressZ=TA_Clamp;
                Texture->PostEditChange(); Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands();
                const FString File=FPackageName::LongPackageNameToFilename(AssetPath,FPackageName::GetAssetPackageExtension());
                IFileManager::Get().MakeDirectory(*FPaths::GetPath(File),true); FSavePackageArgs Args; Args.TopLevelFlags=RF_Public|RF_Standalone;
                if (!UPackage::SavePackage(Package,Texture,*File,Args)) { Error=TEXT("Could not save fixture texture array"); return false; }
            }
            Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands(); TArray64<uint8> Bytes;
            if (!Texture->Source.GetMipData(Bytes,0) || Bytes.Num()!=W*H*Layers*8) { Error=TEXT("Fixture array source dimensions changed"); return false; }
            const FString File=FPackageName::LongPackageNameToFilename(AssetPath,FPackageName::GetAssetPackageExtension()),Snapshot=Name+TEXT(".uasset"),Texels=Name+TEXT(".rgba16f");
            if (IFileManager::Get().Copy(*(Destination/Snapshot),*File)!=COPY_OK || !FFileHelper::SaveArrayToFile(Bytes,*(Destination/Texels))) { Error=TEXT("Could not snapshot array asset and layers"); return false; }
            auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("key"),Key); Row->SetStringField(TEXT("kind"),TEXT("texture2darray"));
            Row->SetStringField(TEXT("asset_path"),AssetPath); Row->SetStringField(TEXT("asset_file"),Snapshot); Row->SetStringField(TEXT("asset_sha256"),HashFile(File));
            Row->SetStringField(TEXT("texels_file"),Texels); Row->SetStringField(TEXT("texels_sha256"),HashFile(Destination/Texels));
            Row->SetNumberField(TEXT("width"),W); Row->SetNumberField(TEXT("height"),H); Row->SetNumberField(TEXT("layers"),Layers); Row->SetNumberField(TEXT("mips"),1);
            Row->SetStringField(TEXT("format"),TEXT("rgba16f_le")); Row->SetStringField(TEXT("filter"),TEXT("nearest")); Row->SetBoolField(TEXT("srgb"),false); Row->SetStringField(TEXT("address"),Which==0 ? TEXT("wrap") : TEXT("clamp"));
            TArray<TSharedPtr<FJsonValue>> Layout; for (int32 L=0;L<Layers;++L) { auto Item=MakeShared<FJsonObject>(); Item->SetNumberField(TEXT("layer"),L); Item->SetNumberField(TEXT("offset"),L*W*H*8); Layout.Add(MakeShared<FJsonValueObject>(Item)); }
            Row->SetArrayField(TEXT("layer_layout"),Layout); Dependencies.Add(MakeShared<FJsonValueObject>(Row)); if (Which==0) Default=Texture;
        }
        return true;
    }
    bool ReadArrayInputs(const TSharedPtr<FJsonObject>& State,TArray<FTextureInput>& Inputs,FString& Error)
    {
        const auto Suite=State->GetObjectField(TEXT("input_suite")); const auto Cases=Suite->GetArrayField(TEXT("cases"));
        if (Suite->Values.Num()!=3 || Suite->GetIntegerField(TEXT("schemaVersion"))!=1 || Suite->GetStringField(TEXT("oracle"))!=TEXT("point_array_emissive_v1") || Cases.Num()<1 || Cases.Num()>16) { Error=TEXT("Invalid array input suite"); return false; }
        TSet<FString> Ids;
        for (const auto& Value:Cases)
        {
            const auto R=Value->AsObject(); FTextureInput I; I.Array=true; double L=0,G=0;
            if (!R || R->Values.Num()!=6 || !R->TryGetStringField(TEXT("id"),I.Id) || I.Id.IsEmpty() || I.Id.Len()>32 || I.Id[0]<'a' || I.Id[0]>'z' || Ids.Contains(I.Id) ||
                !R->TryGetStringField(TEXT("texture"),I.Texture) || (I.Texture!=TEXT("a") && I.Texture!=TEXT("b")) || !R->TryGetNumberField(TEXT("layer"),L) || !FMath::IsFinite(L) || L!=FMath::FloorToDouble(L) || L<0 || L>(I.Texture==TEXT("a") ? 2 : 1) ||
                !R->TryGetNumberField(TEXT("gain"),G) || !FMath::IsFinite(G) || G < -4 || G > 4 || G*16!=FMath::RoundToDouble(G*16)) { Error=TEXT("Invalid array case parameters"); return false; }
            for (TCHAR C:I.Id) if (!((C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-')) { Error=TEXT("Invalid array case ID"); return false; }
            for (const FString& Name:{FString(TEXT("uv_scale")),FString(TEXT("uv_offset"))}) {
                const TArray<TSharedPtr<FJsonValue>>* A=nullptr; if (!R->TryGetArrayField(Name,A) || A->Num()!=2) { Error=TEXT("Invalid array UV pair"); return false; }
                FVector2f Pair; for (int32 C=0;C<2;++C) { double V=0; if (!(*A)[C]->TryGetNumber(V) || !FMath::IsFinite(V) || V < -4 || V > 4 || V*16!=FMath::RoundToDouble(V*16)) { Error=TEXT("Invalid array UV value"); return false; } Pair[C]=float(V); }
                if (Name==TEXT("uv_scale")) I.Scale=Pair; else I.Offset=Pair;
            }
            I.Layer=int32(L); I.Gain=float(G); Ids.Add(I.Id); Inputs.Add(I);
        }
        return true;
    }
    bool LoadArrayResources(const TSharedPtr<FJsonObject>& State,const FString& Capture,TMap<FString,FTextureResource>& Resources,FString& Error)
    {
        const auto Rows=State->GetArrayField(TEXT("dependencies")); if (Rows.Num()!=2) { Error=TEXT("Array replay requires both snapshotted arrays"); return false; }
        for (const auto& Value:Rows) {
            const auto R=Value->AsObject(); const FString Key=R->GetStringField(TEXT("key")),Path=TEXT("/Game/CysfDemo/T_CysfArray")+(Key==TEXT("a") ? FString(TEXT("A")) : FString(TEXT("B")));
            if ((Key!=TEXT("a") && Key!=TEXT("b")) || Resources.Contains(Key) || R->GetStringField(TEXT("asset_path"))!=Path || HashFile(FPackageName::LongPackageNameToFilename(Path,FPackageName::GetAssetPackageExtension()))!=R->GetStringField(TEXT("asset_sha256"))) { Error=TEXT("Active array asset differs from capture"); return false; }
            auto* Texture=LoadObject<UTexture2DArray>(nullptr,*Path); if (!Texture) { Error=TEXT("Array asset missing"); return false; }
            Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands(); FTextureResource Resource; Resource.Asset=Texture;
            Resource.Width=Key==TEXT("a") ? 4 : 3; Resource.Height=Key==TEXT("a") ? 4 : 2; Resource.Layers=Key==TEXT("a") ? 3 : 2; Resource.Wrap=R->GetStringField(TEXT("address"))==TEXT("wrap");
            const auto Address=Resource.Wrap ? TA_Wrap : TA_Clamp;
            if (R->GetStringField(TEXT("kind"))!=TEXT("texture2darray") || R->GetIntegerField(TEXT("width"))!=Resource.Width || R->GetIntegerField(TEXT("height"))!=Resource.Height || R->GetIntegerField(TEXT("layers"))!=Resource.Layers || R->GetIntegerField(TEXT("mips"))!=1 || R->GetStringField(TEXT("format"))!=TEXT("rgba16f_le") || R->GetStringField(TEXT("filter"))!=TEXT("nearest") || R->GetBoolField(TEXT("srgb")) || (R->GetStringField(TEXT("address"))!=TEXT("wrap") && R->GetStringField(TEXT("address"))!=TEXT("clamp")) ||
                Texture->SRGB || !Texture->NeverStream || Texture->Filter!=TF_Nearest || Texture->AddressX!=Address || Texture->AddressY!=Address || Texture->AddressZ!=TA_Clamp || Texture->GetSizeX()!=Resource.Width || Texture->GetSizeY()!=Resource.Height || Texture->GetArraySize()!=Resource.Layers || Texture->GetNumMips()!=1 || Texture->GetPixelFormat()!=PF_FloatRGBA || Texture->Source.GetFormat()!=TSF_RGBA16F || Texture->Source.GetNumSlices()!=Resource.Layers) { Error=TEXT("Array dimensions, format, layers or sampler differ"); return false; }
            const auto Layout=R->GetArrayField(TEXT("layer_layout")); if (Layout.Num()!=Resource.Layers) { Error=TEXT("Array layer layout differs"); return false; }
            for (int32 L=0;L<Resource.Layers;++L) if (Layout[L]->AsObject()->GetIntegerField(TEXT("layer"))!=L || Layout[L]->AsObject()->GetIntegerField(TEXT("offset"))!=L*Resource.Width*Resource.Height*8) { Error=TEXT("Array layer offset differs"); return false; }
            TArray<uint8> Bytes; TArray64<uint8> Source;
            if (!FFileHelper::LoadFileToArray(Bytes,*(Capture/R->GetStringField(TEXT("texels_file")))) || Bytes.Num()!=Resource.Width*Resource.Height*Resource.Layers*8 || HashFile(Capture/R->GetStringField(TEXT("texels_file")))!=R->GetStringField(TEXT("texels_sha256")) || !Texture->Source.GetMipData(Source,0) || Source.Num()!=Bytes.Num() || FMemory::Memcmp(Source.GetData(),Bytes.GetData(),Bytes.Num())!=0) { Error=TEXT("Array texels differ from active source"); return false; }
            Resource.Pixels.SetNum(Bytes.Num()/8); FMemory::Memcpy(Resource.Pixels.GetData(),Bytes.GetData(),Bytes.Num());
            for (const auto& Pixel:Resource.Pixels) { const FLinearColor V(Pixel); for (int32 C=0;C<4;++C) if (!FMath::IsFinite(V.Component(C)) || FMath::Abs(V.Component(C))>16) { Error=TEXT("Array texels must be finite within [-16,16]"); return false; } }
            Resources.Add(Key,MoveTemp(Resource));
        }
        return true;
    }
}
