#include "CyShaderForgeMaterialInputs.h"
#include "Math/Float16Color.h"

namespace CyShaderForge
{
    static TArray<TSharedPtr<FJsonValue>> Vector(const FLinearColor& Value)
    {
        return {MakeShared<FJsonValueNumber>(Value.R),MakeShared<FJsonValueNumber>(Value.G),MakeShared<FJsonValueNumber>(Value.B)};
    }
    TSharedRef<FJsonObject> FMaterialInput::Json() const
    {
        auto Row=MakeShared<FJsonObject>(); Row->SetStringField(TEXT("id"),Id); Row->SetArrayField(TEXT("color"),Vector(Color));
        Row->SetNumberField(TEXT("gain"),Gain); Row->SetArrayField(TEXT("bias"),Vector(Bias)); return Row;
    }
    FLinearColor FMaterialInput::Expected() const
    {
        // GetMaterialEmissive uses max(Emissive, 0) for this standard unlit asset.
        // Direct3D's high-to-low floating resource conversion uses round-to-zero.
        FFloat16Color Half; Half.R.SetTruncate(FMath::Max(0.0f,Color.R*Gain+Bias.R));
        Half.G.SetTruncate(FMath::Max(0.0f,Color.G*Gain+Bias.G)); Half.B.SetTruncate(FMath::Max(0.0f,Color.B*Gain+Bias.B)); Half.A=1.0f;
        return FLinearColor(Half);
    }
    TSharedRef<FJsonObject> DefaultMaterialInputs()
    {
        const TArray<FMaterialInput> Inputs={
            {TEXT("default"),FLinearColor(.25f,.5f,.75f),FLinearColor(0,0,0),1},
            {TEXT("zero"),FLinearColor(0,0,0),FLinearColor(0,0,0),0},
            {TEXT("negative"),FLinearColor(-.5f,.25f,-1),FLinearColor(.125f,-.25f,.5f),.5f},
            {TEXT("hdr"),FLinearColor(2,4,8),FLinearColor(-.5f,.25f,1),2},
            {TEXT("mixed"),FLinearColor(1,.125f,.5f),FLinearColor(.75f,.25f,-.125f),-.5f}};
        TArray<TSharedPtr<FJsonValue>> Cases;
        for (const auto& Input:Inputs) Cases.Add(MakeShared<FJsonValueObject>(Input.Json()));
        auto Suite=MakeShared<FJsonObject>(); Suite->SetNumberField(TEXT("schemaVersion"),1);
        Suite->SetStringField(TEXT("oracle"),TEXT("linear_emissive_v1")); Suite->SetArrayField(TEXT("cases"),Cases); return Suite;
    }
    static bool Number(const TSharedPtr<FJsonValue>& Value, float& Out)
    {
        double N=0;
        if (!Value || !Value->TryGetNumber(N) || !FMath::IsFinite(N) || N < -16 || N > 16 || N*16 != FMath::RoundToDouble(N*16)) return false;
        Out=float(N); return true;
    }
    static bool Color(const TSharedPtr<FJsonObject>& Row, const FString& Key, FLinearColor& Out)
    {
        const TArray<TSharedPtr<FJsonValue>>* Values=nullptr;
        return Row->TryGetArrayField(Key,Values) && Values->Num()==3 && Number((*Values)[0],Out.R) && Number((*Values)[1],Out.G) && Number((*Values)[2],Out.B);
    }
    bool ReadMaterialInputs(const TSharedPtr<FJsonObject>& State, TArray<FMaterialInput>& Inputs, FString& Error)
    {
        const TSharedPtr<FJsonObject>* Suite=nullptr; const TArray<TSharedPtr<FJsonValue>>* Cases=nullptr; double Version=0; FString Oracle;
        if (!State->TryGetObjectField(TEXT("input_suite"),Suite) || (*Suite)->Values.Num()!=3 ||
            !(*Suite)->TryGetNumberField(TEXT("schemaVersion"),Version) || Version!=1 || !(*Suite)->TryGetStringField(TEXT("oracle"),Oracle) || Oracle!=TEXT("linear_emissive_v1") ||
            !(*Suite)->TryGetArrayField(TEXT("cases"),Cases) || Cases->Num()<1 || Cases->Num()>32)
        { Error=TEXT("Invalid controlled Material input suite v1"); return false; }
        TSet<FString> Ids;
        for (const auto& Value:*Cases)
        {
            const TSharedPtr<FJsonObject>* Row=nullptr; FMaterialInput Input;
            if (!Value->TryGetObject(Row) || (*Row)->Values.Num()!=4 || !(*Row)->TryGetStringField(TEXT("id"),Input.Id) ||
                Input.Id.IsEmpty() || Input.Id.Len()>32 || Input.Id[0]<'a' || Input.Id[0]>'z' || Ids.Contains(Input.Id) ||
                !Color(*Row,TEXT("color"),Input.Color) || !Color(*Row,TEXT("bias"),Input.Bias) || !Number((*Row)->TryGetField(TEXT("gain")),Input.Gain))
            { Error=TEXT("Material inputs require unique IDs and finite scalar/vector multiples of 1/16 between -16 and 16"); return false; }
            for (const TCHAR C:Input.Id)
            {
                if (!((C>='a' && C<='z') || (C>='0' && C<='9') || C=='_' || C=='-'))
                { Error=TEXT("Invalid Material input ID"); return false; }
            }
            Ids.Add(Input.Id); Inputs.Add(Input);
        }
        return true;
    }
}
