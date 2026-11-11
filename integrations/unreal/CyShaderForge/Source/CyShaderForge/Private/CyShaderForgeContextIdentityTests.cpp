#include "CyShaderForgeContextIdentity.h"
#include "HAL/IConsoleManager.h"
#include "Misc/AutomationTest.h"
#include "Runtime/Launch/Resources/Version.h"
#include "ShaderCompilerCore.h"
#include "ShaderCompilerJobTypes.h"

#if WITH_DEV_AUTOMATION_TESTS
namespace CyShaderForge
{
    FString PreprocessAvailabilityError();
    bool ContextIdentity(FShaderCompileJob&, FString&, FString&);

    static FShaderCompilerInput IdentityTestInput()
    {
        FShaderCompilerInput Input;
        Input.Target = FShaderTarget(SF_Compute, SP_PCD3D_SM6);
        Input.ShaderFormat = TEXT("PCD3D_SM6");
        Input.EntryPointName = TEXT("MainCS");
        Input.VirtualSourceFilePath = TEXT("/Engine/Private/ContextIdentityTest.usf");
        return Input;
    }

    static FString IdentityTestHash(const FShaderCompilerInput& Input, int32 Permutation = 0, uint32 FormatVersion = 1)
    {
        return BuildContextIdentity(Input, TEXT("FCysfIdentityTestCS"), TEXT(""), Permutation, FormatVersion,
            TEXT("[numthreads(1,1,1)] void MainCS() {}"));
    }

    IMPLEMENT_SIMPLE_AUTOMATION_TEST(FCysfDiagnosticIdentityTest, "CyShaderForge.ContextIdentity.DiagnosticRename",
        EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)
    bool FCysfDiagnosticIdentityTest::RunTest(const FString&)
    {
        FShaderCompilerInput Input = IdentityTestInput();
        const FString Original = IdentityTestHash(Input);
        Input.DebugGroupName = TEXT("/Game/Renamed/Material.Material");
        Input.ShaderName = TEXT("Moved material diagnostic label");
        Input.DebugDescription = TEXT("new compilation diagnostic");
        Input.DebugExtension = TEXT(".new-debug");
        Input.DumpDebugInfoRootPath = TEXT("Z:/OtherMachine/ShaderDebugInfo");
        Input.DumpDebugInfoPath = TEXT("Z:/OtherMachine/ShaderDebugInfo/Renamed");
        Input.ExtraSettings.OfflineCompilerPath = TEXT("Z:/Tools/OfflineCompiler.exe");
        Input.ExtraSettings.bExtractShaderSource = true;
        TestEqual(TEXT("Diagnostic paths and a renamed material do not change compiler identity"), IdentityTestHash(Input), Original);
        return true;
    }

    IMPLEMENT_SIMPLE_AUTOMATION_TEST(FCysfCompilerIdentityTest, "CyShaderForge.ContextIdentity.CompilerInputs",
        EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)
    bool FCysfCompilerIdentityTest::RunTest(const FString&)
    {
        FShaderCompilerInput Input = IdentityTestInput();
        const FString Original = IdentityTestHash(Input);
        TestNotEqual(TEXT("Permutation changes identity"), IdentityTestHash(Input, 1), Original);
        TestNotEqual(TEXT("Compiler format version changes identity"), IdentityTestHash(Input, 0, 2), Original);
        Input.Environment.CompilerFlags.Add(CFLAG_PreferFlowControl);
        TestNotEqual(TEXT("Compiler flags change identity"), IdentityTestHash(Input), Original);
        FShaderCompilerInput Shared = IdentityTestInput();
        Shared.SharedEnvironment = new FSharedShaderCompilerEnvironment();
        Shared.SharedEnvironment->CompilerFlags.Add(CFLAG_PreferFlowControl);
        TestEqual(TEXT("Flattening a shared backend environment preserves identity"), IdentityTestHash(Shared), IdentityTestHash(Input));
        Input = IdentityTestInput();
        Input.EntryPointName = TEXT("OtherEntry");
        TestNotEqual(TEXT("Entry point changes identity"), IdentityTestHash(Input), Original);
        return true;
    }

    IMPLEMENT_SIMPLE_AUTOMATION_TEST(FCysfMissingFormatTest, "CyShaderForge.ContextIdentity.MissingFormat",
        EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)
    bool FCysfMissingFormatTest::RunTest(const FString&)
    {
        FShaderCompileJob Job;
        Job.Input.ShaderFormat = TEXT("CYSF_NONEXISTENT_SHADER_FORMAT");
        FString Identity, Error;
        TestFalse(TEXT("An absent format is rejected without dereferencing it"), ContextIdentity(Job, Identity, Error));
        TestTrue(TEXT("The refusal explains the missing shader format"), Error.Contains(TEXT("CYSF_NONEXISTENT_SHADER_FORMAT")));
        TestTrue(TEXT("No invalid identity is returned"), Identity.IsEmpty());
        return true;
    }

    IMPLEMENT_SIMPLE_AUTOMATION_TEST(FCysfPreprocessPolicyTest, "CyShaderForge.ContextIdentity.JobCachePolicy",
        EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)
    bool FCysfPreprocessPolicyTest::RunTest(const FString&)
    {
#if ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION == 5
        IConsoleVariable* JobCache = IConsoleManager::Get().FindConsoleVariable(TEXT("r.ShaderCompiler.JobCache"));
        if (!TestNotNull(TEXT("UE 5.5 job-cache control exists"), JobCache)) return false;
        const int32 Saved = JobCache->GetInt();
        JobCache->Set(0, ECVF_SetByCode);
        TestFalse(TEXT("Cache disabled makes interception unavailable"), PreprocessAvailabilityError().IsEmpty());
        JobCache->Set(1, ECVF_SetByCode);
        TestTrue(TEXT("Cache enabled permits interception"), PreprocessAvailabilityError().IsEmpty());
        JobCache->Set(Saved, ECVF_SetByCode);
#else
        TestTrue(TEXT("UE 5.6+ always preprocesses before worker submission"), PreprocessAvailabilityError().IsEmpty());
#endif
        return true;
    }
}
#endif
