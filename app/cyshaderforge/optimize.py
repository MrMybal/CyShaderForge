from pathlib import Path
import os
import sys
from cytools_core import CyToolError
from cytools_core.workers import ProcessWorker
from .history import History
from .experiment import evaluate, verify_experiment
from .project import write_json
from .strategies import STRATEGIES, build_prompt
from .pipeline import source_files,stage

def optimize(context,root,backend,*,iterations=3,parent=None,strategies=None,url=None,model=None,timeout=120,memory=None,function_index=None):
    url=url or os.getenv("CYSF_LLM_URL","http://127.0.0.1:11434/v1")
    model=model or os.getenv("CYSF_LLM_MODEL","")
    if not model: raise CyToolError("MissingModel","Set CYSF_LLM_MODEL or pass --model; no model is downloaded automatically")
    requested_strategies=strategies
    worker=ProcessWorker([sys.executable,str(Path(__file__).with_name("llm_worker.py"))],idle_timeout=timeout+5)
    context.runtime.register_worker("llm-"+context.job_id,worker)
    variants=[]
    with History(Path(root)) as h:
        verify_experiment(h,backend)
        branch=parent or h.setting("selected"); project=h.setting("project")
        strategies=requested_strategies or [s for s in STRATEGIES if stage(project['source'])=='compute' or s not in ('shared_memory','thread_groups','work_partition')]
        feedback=[]
        for index in range(iterations):
            context.cancellation.check()
            strategy=strategies[index%len(strategies)]
            source_dir=h.source_dir(branch)
            code=(source_dir/project["source"]["file"]).read_text(encoding="utf-8")
            dependencies={f:(source_dir/f).read_text(encoding="utf-8-sig") for f in source_files(project) if f!=project['source']['file']}
            prompt=build_prompt(project,code,backend.environment()["hardware"],strategy,feedback[-3:],dependencies)
            if function_index is not None:
                from .function_index import automatic
                prompt['function_reuse']=automatic(function_index,context,context.path(f'llm/{index}/functions.json'),project=project,source_root=source_dir)
            if memory: prompt['transformation_memory']=memory.hints(root,strategy)
            prompt_file=context.path(f"llm/{index}/prompt.json"); write_json(prompt_file,prompt)
            context.log(f"LLM proposal {index+1}/{iterations}: {strategy}")
            response=worker.run(context,{"url":url,"model":model,"prompt":prompt,"timeout":timeout,"max_tokens":8192})
            write_json(prompt_file.with_name("response.json"),response)
            if "error" in response: raise CyToolError("ProviderError",f"LLM request failed: {response['error']} (HTTP {response.get('status')})")
            proposal=response["proposal"]
            vid=evaluate(context,h,backend,parent=branch,candidate=proposal["source"],metadata={"provider":"openai-compatible", "url":url,"model":response["model"],
                         "strategy":strategy,"changes":proposal["changes"],"usage":response.get("usage")},function_index=function_index)
            # Keep the full prompt/answer next to the immutable variant, including intermediate steps.
            write_json(h.root/"variants"/vid/"llm.json",{"prompt":prompt,"response":response})
            variants.append(vid); record=h.get(vid)
            if memory: memory.record(root,vid)
            feedback.append({"variant":vid,"status":record["status"],"reason":record["reason"],"benchmarks":record["result"]["benchmarks"]})
            if record["status"]=="valid_improved": branch=vid
            # Intermediate nodes can be selected explicitly for the next optimization call.
    return variants
