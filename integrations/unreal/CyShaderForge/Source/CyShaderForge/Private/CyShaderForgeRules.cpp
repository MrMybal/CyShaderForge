// Platform rules: source rewrites applied by the compile hook to every matching job of one
// shader format. Each format has its own rule file (Config/CyShaderForge/Rules/<Format>.json),
// so a Quest rule can never reach a PC job. The reference implementation, used for offline
// native validation, is app/cyshaderforge/unreal_rules.py: both must take the same decision
// on the same text. A missing or ambiguous anchor leaves the source untouched.
#include "CoreMinimal.h"

namespace CyShaderForge
{
namespace Rules
{
    static const TCHAR* StripDirectionalLight = TEXT("strip-directional-light");

    // Part of the shader map key: bump it whenever a rule changes what it writes.
    const TCHAR* Version() { return TEXT("cysf-rules-2"); }

    bool IsKnown(const FString& Rule) { return Rule == StripDirectionalLight; }

    static bool IsIdentifier(TCHAR C) { return FChar::IsAlnum(C) || C == TEXT('_'); }

    static bool HasWord(const FString& Text, int32 From, const TCHAR* Word)
    {
        const int32 Length = FCString::Strlen(Word);
        for (int32 At = Text.Find(Word, ESearchCase::CaseSensitive, ESearchDir::FromStart, From); At != INDEX_NONE;
             At = Text.Find(Word, ESearchCase::CaseSensitive, ESearchDir::FromStart, At + 1))
        {
            const bool bStart = At == 0 || !IsIdentifier(Text[At - 1]);
            const bool bEnd = At + Length >= Text.Len() || !IsIdentifier(Text[At + Length]);
            if (bStart && bEnd) return true;
        }
        return false;
    }

    // Start of the single line-initial "void Main(" (spaces or tabs allowed before the
    // parenthesis), or INDEX_NONE when there is none or more than one.
    static int32 MainStart(const FString& Source)
    {
        int32 Found = INDEX_NONE, Count = 0;
        for (int32 At = Source.Find(TEXT("void Main"), ESearchCase::CaseSensitive); At != INDEX_NONE;
             At = Source.Find(TEXT("void Main"), ESearchCase::CaseSensitive, ESearchDir::FromStart, At + 1))
        {
            if (At > 0 && Source[At - 1] != TEXT('\n')) continue;
            int32 Next = At + 9;
            while (Next < Source.Len() && (Source[Next] == TEXT(' ') || Source[Next] == TEXT('\t') || Source[Next] == TEXT('\r') || Source[Next] == TEXT('\n') || Source[Next] == TEXT('\f') || Source[Next] == TEXT('\v'))) ++Next;
            if (Next < Source.Len() && Source[Next] == TEXT('(')) { Found = At; ++Count; }
        }
        return Count == 1 ? Found : INDEX_NONE;
    }

    // No Stationary or Movable directional light on the target: Unreal binds a zeroed
    // MobileDirectionalLight buffer and the call adds exactly zero. Removing it also removes
    // the CSM lookup and the static shadow terms it evaluates.
    static bool ApplyStripDirectionalLight(FString& Source, FString& Reason)
    {
        const int32 Main = MainStart(Source);
        if (Main == INDEX_NONE) { Reason = TEXT("no single Main"); return false; }
        const TCHAR* Call = TEXT("\tAccumulateDirectionalLighting(GBuffer,");
        const int32 First = Source.Find(Call, ESearchCase::CaseSensitive, ESearchDir::FromStart, Main);
        if (First == INDEX_NONE) { Reason = TEXT("no directional light call in Main"); return false; }
        if (Source.Find(Call, ESearchCase::CaseSensitive, ESearchDir::FromStart, First + 1) != INDEX_NONE) { Reason = TEXT("several directional light calls in Main"); return false; }
        const int32 Start = First + 1;
        const int32 End = Source.Find(TEXT(";"), ESearchCase::CaseSensitive, ESearchDir::FromStart, Start);
        if (End == INDEX_NONE || Source.Mid(Start, End - Start).Contains(TEXT("\n"))) { Reason = TEXT("directional light call is not a single-line statement"); return false; }
        for (const TCHAR* Name : {TEXT("DirectionalLightShadow"), TEXT("DynamicShadowFactors")})
            if (HasWord(Source, End + 1, Name)) { Reason = FString(Name) + TEXT(" is used after the directional light call"); return false; }
        Source = Source.Left(Start) + TEXT("/* CyShaderForge rule strip-directional-light: removed */") + Source.Mid(End + 1);
        return true;
    }

    // Material code replacement: the generated CalcPixelMaterialInputs is identified by the SHA-256
    // of its normalized text (trailing spaces, blank, #line and _Pragma lines removed), so every
    // permutation of a Material that shares the same code gets the same validated replacement.
    // Twin: cyshaderforge/unreal_material_code.py (find_function, normalize).
    bool FindMaterialFunction(const FString& Source, int32& Start, int32& End)
    {
        const TCHAR* Signature = TEXT("void CalcPixelMaterialInputs(");
        Start = INDEX_NONE;
        for (int32 At = Source.Find(Signature, ESearchCase::CaseSensitive); At != INDEX_NONE;
             At = Source.Find(Signature, ESearchCase::CaseSensitive, ESearchDir::FromStart, At + 1))
        {
            if (At > 0 && Source[At - 1] != TEXT('\n')) continue;
            if (Start != INDEX_NONE) return false;  // several definitions: ambiguous
            Start = At;
        }
        if (Start == INDEX_NONE) return false;
        const int32 Open = Source.Find(TEXT("{"), ESearchCase::CaseSensitive, ESearchDir::FromStart, Start);
        if (Open == INDEX_NONE) return false;
        int32 Depth = 0;
        for (int32 At = Open; At < Source.Len(); ++At)
        {
            Depth += (Source[At] == TEXT('{')) - (Source[At] == TEXT('}'));
            if (Depth == 0) { End = At + 1; return true; }
        }
        return false;
    }

    FString NormalizeMaterialFunction(const FString& Text)
    {
        TArray<FString> Lines;
        Text.ParseIntoArray(Lines, TEXT("\n"), false);
        FString Out;
        for (FString& Line : Lines)
        {
            Line.TrimEndInline();
            const FString Trimmed = Line.TrimStart();
            if (Trimmed.IsEmpty() || Trimmed.StartsWith(TEXT("#line"), ESearchCase::CaseSensitive) || Trimmed.StartsWith(TEXT("_Pragma"), ESearchCase::CaseSensitive)) continue;
            if (!Out.IsEmpty()) Out += TEXT("\n");
            Out += Line;
        }
        return Out;
    }

    bool Apply(const FString& Rule, const FString& ShaderType, FString& Source, FString& Reason)
    {
        if (Rule == StripDirectionalLight)
        {
            if (!ShaderType.StartsWith(TEXT("TMobileBasePassPS"), ESearchCase::CaseSensitive)) { Reason = TEXT("shader type not covered"); return false; }
            return ApplyStripDirectionalLight(Source, Reason);
        }
        Reason = TEXT("unknown rule ") + Rule;
        return false;
    }
}
}
