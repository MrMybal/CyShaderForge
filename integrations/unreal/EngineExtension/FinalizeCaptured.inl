    // Reproduce the engine's own post-preprocess step for a modified captured job.
    // This lives in the existing friend class so StripCode remains private.
    static void CysfFinalizeCaptured(FShaderCompileJob& Job)
    {
        Job.bInputHashSet=false;
        Job.Input.Hash=FShaderCompilerInputHash::Zero;
        auto Finalize=[&Job](FShaderPreprocessOutput& Output)
        {
            if (!Job.Input.Environment.CompilerFlags.Contains(CFLAG_DisableSourceStripping))
            {
                Output.StripCode(Job.Input.NeedsOriginalShaderSource());
                const FShaderCompilerInputHash Hash=Job.GetInputHash();
                const auto Prefix=GetShaderSourceDebugHashPrefix();
                const auto Source=Output.GetSourceView();
                const int32 Position=Source.Find(Prefix);
                if (Position!=INDEX_NONE)
                {
                    const int32 Begin=Position+Prefix.Len(); int32 End=Begin;
                    while (End<Source.Len() && Source[End]!=FShaderSource::CharType('\n')) ++End;
                    FShaderSource::TStringBuilder<2*sizeof(FShaderCompilerInputHash::ByteArray)+1> Text;
                    Text<<Hash;
                    if (End-Begin==Text.Len())
                        FMemory::Memcpy(Output.EditSource().GetData()+Begin,Text.GetData(),sizeof(FShaderSource::CharType)*Text.Len());
                }
            }
            Output.CompressCode();
        };
        Finalize(Job.PreprocessOutput);
        // CYSF_SECONDARY_POSTPROCESS
    }
