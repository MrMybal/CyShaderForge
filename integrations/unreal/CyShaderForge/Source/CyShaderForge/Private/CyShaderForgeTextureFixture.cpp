#include "CyShaderForgeTextureFixture.h"
#include "CyShaderForgeArrayFixture.h"
#include "Engine/Texture2D.h"
#include "HAL/FileManager.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "RenderingThread.h"
#include "UObject/Package.h"
#include "UObject/SavePackage.h"

namespace CyShaderForge
{
    FString HashFile(const FString&);
    static TArray<TSharedPtr<FJsonValue>> Pair(FVector2f V) { return {MakeShared<FJsonValueNumber>(V.X),MakeShared<FJsonValueNumber>(V.Y)}; }
    TSharedRef<FJsonObject> FTextureInput::Json() const
    {
        auto R=MakeShared<FJsonObject>(); R->SetStringField(TEXT("id"),Id); R->SetStringField(TEXT("texture"),Texture);
        R->SetArrayField(TEXT("uv_scale"),Pair(Scale)); R->SetArrayField(TEXT("uv_offset"),Pair(Offset)); R->SetNumberField(TEXT("gain"),Gain); if (Mipped) R->SetNumberField(TEXT("lod"),Lod); if (Array) R->SetNumberField(TEXT("layer"),Layer); return R;
    }
    TSharedRef<FJsonObject> DefaultTextureInputs(bool Mipped,bool Trilinear)
    {
        TArray<FTextureInput> Inputs={
            {TEXT("base"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1},
            {TEXT("wrap"),TEXT("a"),FVector2f(2,2),FVector2f(-.25f,.25f),.5f},
            {TEXT("clamp"),TEXT("b"),FVector2f(2,-1),FVector2f(-.25f,1.25f),2},
            {TEXT("zero"),TEXT("b"),FVector2f(0,0),FVector2f(.375f,.625f),0}};
        if (Mipped) Inputs={
            {TEXT("base"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,0,true},
            {TEXT("mip1"),TEXT("a"),FVector2f(2,2),FVector2f(-.25f,.25f),.5f,1,true},
            {TEXT("last"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,3,true},
            {TEXT("clamp"),TEXT("b"),FVector2f(2,-1),FVector2f(-.25f,1.25f),2,1,true},
            {TEXT("border"),TEXT("b"),FVector2f(0,0),FVector2f(0,1),1,0,true},
            {TEXT("zero"),TEXT("b"),FVector2f(1,1),FVector2f(0,0),0,2,true}};
        if (Trilinear) Inputs={
            {TEXT("base"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,0,true,true},
            {TEXT("quarter"),TEXT("a"),FVector2f(2,2),FVector2f(-.25f,.25f),.5f,.25f,true,true},
            {TEXT("half"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,.5f,true,true},
            {TEXT("near_next"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,.9375f,true,true},
            {TEXT("upper"),TEXT("a"),FVector2f(2,-1),FVector2f(-.25f,1.25f),1,1.5f,true,true},
            {TEXT("last"),TEXT("a"),FVector2f(1,1),FVector2f(0,0),1,3,true,true},
            {TEXT("clamp"),TEXT("b"),FVector2f(2,-1),FVector2f(-.25f,1.25f),2,1.25f,true,true},
            {TEXT("zero"),TEXT("b"),FVector2f(1,1),FVector2f(0,0),0,.5f,true,true}};
        TArray<TSharedPtr<FJsonValue>> Cases; for (const auto& Input:Inputs) Cases.Add(MakeShared<FJsonValueObject>(Input.Json()));
        auto R=MakeShared<FJsonObject>(); R->SetNumberField(TEXT("schemaVersion"),1); R->SetStringField(TEXT("oracle"),Trilinear ? TEXT("trilinear_emissive_coarse_grid4_v1") : Mipped ? TEXT("bilinear_mip_emissive_grid16_v1") : TEXT("point_texture_emissive_v1")); R->SetArrayField(TEXT("cases"),Cases); return R;
    }
    bool PrepareTextureAssets(const FString& Destination,TArray<TSharedPtr<FJsonValue>>& Dependencies,UTexture2D*& Default,FString& Error,bool Mipped,bool Trilinear)
    {
        for (int32 Which=0;Which<2;++Which)
        {
            const FString Key=Which==0 ? TEXT("a") : TEXT("b"), Name=Trilinear ? (Which==0 ? TEXT("T_CysfTriA") : TEXT("T_CysfTriB")) : Mipped ? (Which==0 ? TEXT("T_CysfMipA") : TEXT("T_CysfMipB")) : (Which==0 ? TEXT("T_CysfA") : TEXT("T_CysfB"));
            const FString AssetPath=TEXT("/Game/CysfDemo/")+Name;
            const int32 Width=Mipped ? (Which==0 ? 8 : 4) : (Which==0 ? 4 : 3), Height=Mipped ? Width : (Which==0 ? 4 : 2), Mips=Mipped ? (Which==0 ? 4 : 3) : 1;
            UTexture2D* Texture=LoadObject<UTexture2D>(nullptr,*AssetPath);
            if (!Texture)
            {
                UPackage* Package=CreatePackage(*AssetPath); Texture=NewObject<UTexture2D>(Package,*Name,RF_Public|RF_Standalone);
                TArray<FFloat16Color> Pixels;
                for (int32 Mip=0;Mip<Mips;++Mip)
                for (int32 Y=0;Y<FMath::Max(1,Height>>Mip);++Y) for (int32 X=0;X<FMath::Max(1,Width>>Mip);++X)
                    Pixels.Add(FFloat16Color(Mipped ? FLinearColor((X+1)*.125f+Mip*2+Which*.5f,(Y+1)*.125f+Mip*.5f,((X+Y)%4+1)*.125f+Mip,1) : Which==0 ? FLinearColor((X+1)*.25f,(Y+1)*.125f,((X+Y)%4+1)*.25f,1) :
                        FLinearColor((X+1)*.5f,(Y+1)*.5f,(X+3*Y+1)*.25f,1)));
                Texture->Source.Init(Width,Height,1,Mips,TSF_RGBA16F,reinterpret_cast<const uint8*>(Pixels.GetData()));
                Texture->SRGB=false; Texture->CompressionSettings=TC_HDR; Texture->MipGenSettings=Mipped ? TMGS_LeaveExistingMips : TMGS_NoMipmaps;
                Texture->NeverStream=true; Texture->Filter=Trilinear ? TF_Trilinear : Mipped ? TF_Bilinear : TF_Nearest; Texture->AddressX=Texture->AddressY=Which==0 ? TA_Wrap : TA_Clamp;
                Texture->PostEditChange(); Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands();
                const FString File=FPackageName::LongPackageNameToFilename(AssetPath,FPackageName::GetAssetPackageExtension());
                IFileManager::Get().MakeDirectory(*FPaths::GetPath(File),true); FSavePackageArgs Args; Args.TopLevelFlags=RF_Public|RF_Standalone;
                if (!UPackage::SavePackage(Package,Texture,*File,Args)) { Error=TEXT("Could not save fixture texture"); return false; }
            }
            Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands();
            TArray64<uint8> Bytes;
            TArray<TSharedPtr<FJsonValue>> Layout;
            for (int32 Mip=0;Mip<Mips;++Mip) {
                TArray64<uint8> Part; const int32 W=FMath::Max(1,Width>>Mip),H=FMath::Max(1,Height>>Mip);
                if (!Texture->Source.GetMipData(Part,Mip) || Part.Num()!=W*H*8) { Error=TEXT("Fixture texture source dimensions changed"); return false; }
                auto L=MakeShared<FJsonObject>(); L->SetNumberField(TEXT("width"),W); L->SetNumberField(TEXT("height"),H); L->SetNumberField(TEXT("offset"),Bytes.Num()); Layout.Add(MakeShared<FJsonValueObject>(L)); Bytes.Append(Part);
            }
            const FString AssetFile=FPackageName::LongPackageNameToFilename(AssetPath,FPackageName::GetAssetPackageExtension());
            const FString Snapshot=Name+TEXT(".uasset"), Texels=Name+TEXT(".rgba16f");
            if (IFileManager::Get().Copy(*(Destination/Snapshot),*AssetFile)!=COPY_OK || !FFileHelper::SaveArrayToFile(Bytes,*(Destination/Texels)))
            { Error=TEXT("Could not snapshot texture asset and texels"); return false; }
            auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("key"),Key); Row->SetStringField(TEXT("kind"),TEXT("texture2d"));
            Row->SetStringField(TEXT("asset_path"),AssetPath); Row->SetStringField(TEXT("asset_file"),Snapshot); Row->SetStringField(TEXT("asset_sha256"),HashFile(AssetFile));
            Row->SetStringField(TEXT("texels_file"),Texels); Row->SetStringField(TEXT("texels_sha256"),HashFile(Destination/Texels));
            Row->SetNumberField(TEXT("width"),Width); Row->SetNumberField(TEXT("height"),Height); Row->SetNumberField(TEXT("mips"),Mips); if (Mipped) Row->SetArrayField(TEXT("mip_layout"),Layout);
            Row->SetStringField(TEXT("format"),TEXT("rgba16f_le")); Row->SetStringField(TEXT("filter"),Trilinear ? TEXT("trilinear") : Mipped ? TEXT("bilinear") : TEXT("nearest")); Row->SetBoolField(TEXT("srgb"),false);
            Row->SetStringField(TEXT("address"),Which==0 ? TEXT("wrap") : TEXT("clamp")); Dependencies.Add(MakeShared<FJsonValueObject>(Row));
            if (Which==0) Default=Texture;
        }
        return true;
    }
    static bool Number(const TSharedPtr<FJsonValue>& V,float& Result)
    {
        double N=0; if (!V || !V->TryGetNumber(N) || !FMath::IsFinite(N) || N < -4 || N > 4 || N*16!=FMath::RoundToDouble(N*16)) return false;
        Result=float(N); return true;
    }
    static bool ReadPair(const TSharedPtr<FJsonObject>& R,const FString& Name,FVector2f& V)
    {
        const TArray<TSharedPtr<FJsonValue>>* A=nullptr;
        return R->TryGetArrayField(Name,A) && A->Num()==2 && Number((*A)[0],V.X) && Number((*A)[1],V.Y);
    }
    bool ReadTextureInputs(const TSharedPtr<FJsonObject>& State,TArray<FTextureInput>& Inputs,FString& Error)
    {
        if (State->GetStringField(TEXT("asset_path"))==TEXT("/Game/CysfDemo/M_ArrayTextured")) return ReadArrayInputs(State,Inputs,Error);
        const TSharedPtr<FJsonObject>* Suite=nullptr; const TArray<TSharedPtr<FJsonValue>>* Cases=nullptr; double Version=0; FString Oracle;
        if (!State->TryGetObjectField(TEXT("input_suite"),Suite) || (*Suite)->Values.Num()!=3 || !(*Suite)->TryGetNumberField(TEXT("schemaVersion"),Version) || Version!=1 ||
            !(*Suite)->TryGetStringField(TEXT("oracle"),Oracle) || (Oracle!=TEXT("point_texture_emissive_v1") && Oracle!=TEXT("bilinear_mip_emissive_grid16_v1") && Oracle!=TEXT("trilinear_emissive_coarse_grid4_v1")) || !(*Suite)->TryGetArrayField(TEXT("cases"),Cases) || Cases->Num()<1 || Cases->Num()>16)
        { Error=TEXT("Invalid texture Material input suite v1"); return false; }
        const FString ExpectedMaterial=Oracle==TEXT("trilinear_emissive_coarse_grid4_v1") ? TEXT("/Game/CysfDemo/M_Trilinear") : Oracle==TEXT("bilinear_mip_emissive_grid16_v1") ? TEXT("/Game/CysfDemo/M_MipTextured") : TEXT("/Game/CysfDemo/M_Textured");
        if (State->GetStringField(TEXT("asset_path"))!=ExpectedMaterial) { Error=TEXT("Texture input profile differs from material asset"); return false; }
        TSet<FString> Ids;
        for (const auto& Value:*Cases)
        {
            const TSharedPtr<FJsonObject>* Row=nullptr; FTextureInput Input; Input.Trilinear=Oracle==TEXT("trilinear_emissive_coarse_grid4_v1"); Input.Mipped=Input.Trilinear || Oracle==TEXT("bilinear_mip_emissive_grid16_v1");
            if (!Value->TryGetObject(Row) || (*Row)->Values.Num()!=(Input.Mipped ? 6 : 5) || !(*Row)->TryGetStringField(TEXT("id"),Input.Id) || Input.Id.IsEmpty() || Input.Id.Len()>32 ||
                Input.Id[0]<'a' || Input.Id[0]>'z' || Ids.Contains(Input.Id) || !(*Row)->TryGetStringField(TEXT("texture"),Input.Texture) || (Input.Texture!=TEXT("a") && Input.Texture!=TEXT("b")) ||
                !ReadPair(*Row,TEXT("uv_scale"),Input.Scale) || !ReadPair(*Row,TEXT("uv_offset"),Input.Offset) || !Number((*Row)->TryGetField(TEXT("gain")),Input.Gain))
            { Error=TEXT("Invalid texture Material case parameters"); return false; }
            for (TCHAR C:Input.Id) if (!((C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-')) { Error=TEXT("Invalid texture case ID"); return false; }
            if (Input.Mipped) { double Lod=0; if (!(*Row)->TryGetNumberField(TEXT("lod"),Lod) || !FMath::IsFinite(Lod) || (Input.Trilinear ? Lod*16!=FMath::RoundToDouble(Lod*16) : Lod!=FMath::FloorToDouble(Lod)) || Lod<0 || Lod>(Input.Texture==TEXT("a") ? 3 : 2)) { Error=TEXT("Invalid explicit mip level"); return false; } Input.Lod=float(Lod); }
            Ids.Add(Input.Id); Inputs.Add(Input);
        }
        return true;
    }
    bool LoadTextureResources(const TSharedPtr<FJsonObject>& State,const FString& Capture,TMap<FString,FTextureResource>& Resources,FString& Error)
    {
        if (State->GetStringField(TEXT("asset_path"))==TEXT("/Game/CysfDemo/M_ArrayTextured")) return LoadArrayResources(State,Capture,Resources,Error);
        const TArray<TSharedPtr<FJsonValue>>* Rows=nullptr;
        if (!State->TryGetArrayField(TEXT("dependencies"),Rows) || Rows->Num()!=2) { Error=TEXT("Texture replay requires both snapshotted textures"); return false; }
        for (const auto& Value:*Rows)
        {
            const auto Row=Value->AsObject(); const bool Trilinear=State->GetStringField(TEXT("asset_path"))==TEXT("/Game/CysfDemo/M_Trilinear"), Mipped=Trilinear || State->GetStringField(TEXT("asset_path"))==TEXT("/Game/CysfDemo/M_MipTextured"); const FString Key=Row->GetStringField(TEXT("key"));
            if ((Key!=TEXT("a") && Key!=TEXT("b")) || Resources.Contains(Key)) { Error=TEXT("Unknown or duplicate fixture texture"); return false; }
            const FString AssetPath=Row->GetStringField(TEXT("asset_path")), ExpectedPath=Trilinear ? (Key==TEXT("a") ? TEXT("/Game/CysfDemo/T_CysfTriA") : TEXT("/Game/CysfDemo/T_CysfTriB")) : Mipped ? (Key==TEXT("a") ? TEXT("/Game/CysfDemo/T_CysfMipA") : TEXT("/Game/CysfDemo/T_CysfMipB")) : (Key==TEXT("a") ? TEXT("/Game/CysfDemo/T_CysfA") : TEXT("/Game/CysfDemo/T_CysfB"));
            if (AssetPath!=ExpectedPath || HashFile(FPackageName::LongPackageNameToFilename(AssetPath,FPackageName::GetAssetPackageExtension()))!=Row->GetStringField(TEXT("asset_sha256")))
            { Error=TEXT("Active texture asset differs from captured snapshot"); return false; }
            FTextureResource Resource; Resource.Bilinear=Mipped; Resource.Trilinear=Trilinear; Resource.Mips=Mipped ? (Key==TEXT("a") ? 4 : 3) : 1; Resource.Asset=LoadObject<UTexture2D>(nullptr,*AssetPath);
            if (!Resource.Asset) { Error=TEXT("Fixture texture missing"); return false; }
            UTexture2D* Texture=Cast<UTexture2D>(Resource.Asset); Texture->FinishCachePlatformData(); Texture->UpdateResource(); FlushRenderingCommands();
            Resource.Width=Row->GetIntegerField(TEXT("width")); Resource.Height=Row->GetIntegerField(TEXT("height")); Resource.Wrap=Row->GetStringField(TEXT("address"))==TEXT("wrap");
            const TextureAddress Address=Resource.Wrap ? TA_Wrap : TA_Clamp;
            if (Resource.Width<1 || Resource.Width>16 || Resource.Height<1 || Resource.Height>16 || Row->GetStringField(TEXT("kind"))!=TEXT("texture2d") ||
                (Row->GetStringField(TEXT("address"))!=TEXT("wrap") && Row->GetStringField(TEXT("address"))!=TEXT("clamp")) || Row->GetStringField(TEXT("format"))!=TEXT("rgba16f_le") || Row->GetStringField(TEXT("filter"))!=(Trilinear ? TEXT("trilinear") : Mipped ? TEXT("bilinear") : TEXT("nearest")) || Row->GetBoolField(TEXT("srgb")) || Row->GetIntegerField(TEXT("mips"))!=Resource.Mips ||
                Texture->SRGB || Texture->Filter!=(Trilinear ? TF_Trilinear : Mipped ? TF_Bilinear : TF_Nearest) || Texture->AddressX!=Address || Texture->AddressY!=Address || Texture->GetSizeX()!=Resource.Width || Texture->GetSizeY()!=Resource.Height ||
                Texture->GetNumMips()!=Resource.Mips || Texture->GetPixelFormat()!=PF_FloatRGBA || Texture->Source.GetFormat()!=TSF_RGBA16F)
            { Error=TEXT("Texture format, dimensions, mips, color space or sampler differs from capture"); return false; }
            TArray<uint8> Bytes; TArray64<uint8> Source;
            for (int32 Mip=0;Mip<Resource.Mips;++Mip) { TArray64<uint8> Part; const int32 W=FMath::Max(1,Resource.Width>>Mip),H=FMath::Max(1,Resource.Height>>Mip);
                Resource.MipOffsets.Add(Source.Num()/8);
                if (!Texture->Source.GetMipData(Part,Mip) || Part.Num()!=W*H*8) { Error=TEXT("Active texture mip chain differs"); return false; }
                if (Mipped) { const auto Layout=Row->GetArrayField(TEXT("mip_layout")); if (Layout.Num()!=Resource.Mips || Layout[Mip]->AsObject()->GetIntegerField(TEXT("width"))!=W || Layout[Mip]->AsObject()->GetIntegerField(TEXT("height"))!=H || Layout[Mip]->AsObject()->GetIntegerField(TEXT("offset"))!=Source.Num()) { Error=TEXT("Mip layout differs"); return false; } }
                Source.Append(Part);
            }
            if (!FFileHelper::LoadFileToArray(Bytes,*(Capture/Row->GetStringField(TEXT("texels_file")))) || Bytes.Num()!=Source.Num() ||
                HashFile(Capture/Row->GetStringField(TEXT("texels_file")))!=Row->GetStringField(TEXT("texels_sha256")) || Source.Num()!=Bytes.Num() ||
                FMemory::Memcmp(Bytes.GetData(),Source.GetData(),Bytes.Num())!=0)
            { Error=TEXT("Captured texels differ from active texture source"); return false; }
            Resource.Pixels.SetNum(Bytes.Num()/8); FMemory::Memcpy(Resource.Pixels.GetData(),Bytes.GetData(),Bytes.Num());
            for (const auto& Pixel:Resource.Pixels) { const FLinearColor V(Pixel); for (int32 C=0;C<4;++C) if (!FMath::IsFinite(V.Component(C)) || FMath::Abs(V.Component(C))>16) { Error=TEXT("Texture texels must be finite and within [-16,16]"); return false; } }
            Resources.Add(Key,MoveTemp(Resource));
        }
        return true;
    }
    FLinearColor FTextureResource::Expected(const FTextureInput& Input,int32 X,int32 Y,const FIntPoint& Size) const
    {
        float U=(float(X)+.5f)*(1.0f/float(Size.X))*Input.Scale.X+Input.Offset.X;
        float V=(float(Y)+.5f)*(1.0f/float(Size.Y))*Input.Scale.Y+Input.Offset.Y;
        if (Trilinear) {
            const int32 Low=FMath::FloorToInt(Input.Lod),High=FMath::Min(Low+1,Mips-1),GW=FMath::Max(1,Width>>High)*4,GH=FMath::Max(1,Height>>High)*4;
            U=FMath::FloorToFloat(U*GW+.5f)/float(GW); V=FMath::FloorToFloat(V*GH+.5f)/float(GH);
            auto Level=[&](int32 Lod) {
                const int32 W=FMath::Max(1,Width>>Lod),H=FMath::Max(1,Height>>Lod);
                const float SX=U*W-.5f,SY=V*H-.5f; const int32 IX=FMath::FloorToInt(SX),IY=FMath::FloorToInt(SY); const float FX=SX-IX,FY=SY-IY;
                auto Sample=[&](int32 X0,int32 Y0) { const int32 TX0=Wrap ? (X0%W+W)%W : FMath::Clamp(X0,0,W-1),TY0=Wrap ? (Y0%H+H)%H : FMath::Clamp(Y0,0,H-1); return FLinearColor(Pixels[MipOffsets[Lod]+TY0*W+TX0]); };
                const FLinearColor A=Sample(IX,IY)*(1-FX)+Sample(IX+1,IY)*FX,B=Sample(IX,IY+1)*(1-FX)+Sample(IX+1,IY+1)*FX; return A*(1-FY)+B*FY;
            };
            const float F=Input.Lod-Low; const FLinearColor C=Level(Low)*(1-F)+Level(High)*F;
            FFloat16Color R; R.R.SetTruncate(FMath::Max(0.0f,C.R*Input.Gain)); R.G.SetTruncate(FMath::Max(0.0f,C.G*Input.Gain)); R.B.SetTruncate(FMath::Max(0.0f,C.B*Input.Gain)); R.A=1; return FLinearColor(R);
        }
        if (Bilinear) {
            const int32 W=FMath::Max(1,Width>>int32(Input.Lod)),H=FMath::Max(1,Height>>int32(Input.Lod));
            U=FMath::FloorToFloat(U*(W*16)+.5f)/float(W*16); V=FMath::FloorToFloat(V*(H*16)+.5f)/float(H*16);
            const float SX=U*W-.5f,SY=V*H-.5f; const int32 IX=FMath::FloorToInt(SX),IY=FMath::FloorToInt(SY); const float FX=SX-IX,FY=SY-IY;
            auto Sample=[&](int32 X0,int32 Y0) { const int32 TX0=Wrap ? (X0%W+W)%W : FMath::Clamp(X0,0,W-1),TY0=Wrap ? (Y0%H+H)%H : FMath::Clamp(Y0,0,H-1); return FLinearColor(Pixels[MipOffsets[int32(Input.Lod)]+TY0*W+TX0]); };
            const FLinearColor A=Sample(IX,IY)*(1-FX)+Sample(IX+1,IY)*FX,B=Sample(IX,IY+1)*(1-FX)+Sample(IX+1,IY+1)*FX,C=A*(1-FY)+B*FY;
            FFloat16Color R; R.R.SetTruncate(FMath::Max(0.0f,C.R*Input.Gain)); R.G.SetTruncate(FMath::Max(0.0f,C.G*Input.Gain)); R.B.SetTruncate(FMath::Max(0.0f,C.B*Input.Gain)); R.A=1; return FLinearColor(R);
        }
        if (Wrap) { U-=FMath::FloorToFloat(U); V-=FMath::FloorToFloat(V); }
        const int32 TX=FMath::Clamp(FMath::FloorToInt(U*Width),0,Width-1), TY=FMath::Clamp(FMath::FloorToInt(V*Height),0,Height-1);
        const FLinearColor Color(Pixels[(Input.Array ? Input.Layer*Width*Height : 0)+TY*Width+TX]); FFloat16Color Result;
        Result.R.SetTruncate(FMath::Max(0.0f,Color.R*Input.Gain)); Result.G.SetTruncate(FMath::Max(0.0f,Color.G*Input.Gain)); Result.B.SetTruncate(FMath::Max(0.0f,Color.B*Input.Gain)); Result.A=1;
        return FLinearColor(Result);
    }
}
