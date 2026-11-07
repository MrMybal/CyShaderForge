#include "CyShaderForgeBridge.h"
#include "Dom/JsonObject.h"
#include "HAL/FileManager.h"
#include "Misc/Paths.h"

namespace CyShaderForge
{
    TSharedPtr<FJsonObject> ReadJson(const FString&);
    bool WriteJson(const FString&, const TSharedRef<FJsonObject>&);

    bool CompileBatch(const FString& PlanFile, const FString& Destination, FString& Error)
    {
        const int64 PlanSize = IFileManager::Get().FileSize(*PlanFile);
        if (PlanSize < 0 || PlanSize > 16 * 1024 * 1024)
        {
            Error = TEXT("Missing or oversized batch plan"); return false;
        }
        const auto Plan = ReadJson(PlanFile);
        const TArray<TSharedPtr<FJsonValue>>* Jobs = nullptr;
        double Version = 0;
        if (!Plan || !Plan->TryGetNumberField(TEXT("schemaVersion"), Version) || Version != 1
            || !Plan->TryGetArrayField(TEXT("jobs"), Jobs) || Jobs->IsEmpty() || Jobs->Num() > 128)
        {
            Error = TEXT("CompileBatch requires a v1 plan with 1 to 128 jobs"); return false;
        }
        if (IFileManager::Get().DirectoryExists(*Destination))
        {
            Error = TEXT("Choose a new batch destination"); return false;
        }
        TSet<FString> Ids;
        for (const auto& Value : *Jobs)
        {
            if (!Value.IsValid() || Value->Type != EJson::Object)
            {
                Error = TEXT("Each batch job must be an object"); return false;
            }
            const auto Row = Value->AsObject(); FString Id, Capture, Candidate;
            if (!Row || !Row->TryGetStringField(TEXT("id"), Id) || Id.IsEmpty() || Id.Len() > 64
                || Ids.Contains(Id) || !Row->TryGetStringField(TEXT("capture"), Capture)
                || !Row->TryGetStringField(TEXT("candidate"), Candidate)
                || FPaths::IsRelative(Capture) || FPaths::IsRelative(Candidate))
            {
                Error = TEXT("Jobs require distinct IDs and absolute capture/candidate paths"); return false;
            }
            for (const TCHAR Ch : Id)
            {
                if (!FChar::IsAlnum(Ch) && Ch != TEXT('_') && Ch != TEXT('-'))
                {
                    Error = TEXT("Job IDs may only contain letters, digits, underscores and hyphens"); return false;
                }
            }
            const int64 Size = IFileManager::Get().FileSize(*Candidate);
            if (Size < 0 || Size > 2 * 1024 * 1024)
            {
                Error = TEXT("Missing or oversized candidate"); return false;
            }
            Ids.Add(Id);
        }
        IFileManager::Get().MakeDirectory(*Destination, true);
        auto Report = MakeShared<FJsonObject>();
        Report->SetNumberField(TEXT("schemaVersion"), 1);
        Report->SetBoolField(TEXT("outputs_validated"), false);
        Report->SetBoolField(TEXT("benchmarked"), false);
        TArray<TSharedPtr<FJsonValue>> Results;
        for (const auto& Value : *Jobs)
        {
            const auto Input = Value->AsObject(); const FString Id = Input->GetStringField(TEXT("id"));
            const FString Capture = Input->GetStringField(TEXT("capture"));
            const auto Manifest = ReadJson(Capture / TEXT("capture.json"));
            auto Row = MakeShared<FJsonObject>(); Row->SetStringField(TEXT("id"), Id);
            FString OriginalError, CandidateError, SourceName;
            const bool ValidSource = Manifest && Manifest->TryGetStringField(TEXT("source"), SourceName)
                && !SourceName.IsEmpty() && FPaths::IsRelative(SourceName) && !SourceName.Contains(TEXT(".."))
                && !SourceName.Contains(TEXT(":"));
            if (!ValidSource) OriginalError = TEXT("Capture manifest needs a confined source path");
            const bool OriginalRecorded = ValidSource && CompileCapture(Capture, Capture / SourceName,
                Destination / Id / TEXT("original"), OriginalError);
            const auto OriginalReceipt = OriginalRecorded ? ReadJson(Destination / Id / TEXT("original/compilation.json")) : nullptr;
            const bool Original = OriginalReceipt && OriginalReceipt->GetBoolField(TEXT("compiled"));
            const bool CandidateRecorded = Original && CompileCapture(Capture, Input->GetStringField(TEXT("candidate")),
                Destination / Id / TEXT("candidate"), CandidateError);
            const auto CandidateReceipt = CandidateRecorded ? ReadJson(Destination / Id / TEXT("candidate/compilation.json")) : nullptr;
            const bool Candidate = CandidateReceipt && CandidateReceipt->GetBoolField(TEXT("compiled"));
            if (OriginalRecorded && !Original) OriginalError = TEXT("Original shader rejected; see compilation diagnostics");
            if (CandidateRecorded && !Candidate) CandidateError = TEXT("Candidate shader rejected; see compilation diagnostics");
            Row->SetBoolField(TEXT("original_compiled"), Original);
            Row->SetBoolField(TEXT("candidate_compiled"), Candidate);
            Row->SetStringField(TEXT("original_error"), OriginalError);
            Row->SetStringField(TEXT("candidate_error"), CandidateError);
            Results.Add(MakeShared<FJsonValueObject>(Row));
            Report->SetArrayField(TEXT("jobs"), Results);
            Report->SetBoolField(TEXT("complete"), Results.Num() == Jobs->Num());
            if (!WriteJson(Destination / TEXT("compile-batch.json"), Report))
            {
                Error = TEXT("Could not save batch progress"); return false;
            }
        }
        // A finished batch may contain rejected jobs; callers inspect each result.
        return true;
    }
}
