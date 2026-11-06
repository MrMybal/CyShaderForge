"""Small, reusable, single-transformation prompts. No guaranteed speedup."""
STRATEGIES = {
    "memory_access": "Reorganize buffer/texture accesses for locality and coalescing. Preserve every binding, format and output.",
    "data_reuse": "Reuse values already loaded by a thread to reduce duplicate memory reads.",
    "shared_memory": "Try groupshared storage to reuse data between threads. Keep barriers uniform and handle partial groups safely.",
    "work_partition": "Change how work is partitioned among threads without changing output coverage or introducing data races.",
    "thread_groups": "Try one alternative numthreads layout within the reported backend/device dimensions, invocation and shared-memory limits. Preserve coverage.",
    "loop_unroll": "Change the unrolling of one loop. Preserve arithmetic semantics and bounds checks.",
    "redundant_math": "Remove redundant calculations without changing precision, operation permissions or integer overflow semantics."
}

def build_prompt(project,code,hardware,strategy,feedback,dependencies):
    from .pipeline import stage
    selected_stage=stage(project['source'])
    if strategy not in STRATEGIES: raise ValueError("Unknown optimization strategy")
    if selected_stage not in ('compute','mesh','amplification') and strategy in ('shared_memory','thread_groups','work_partition'): raise ValueError('This strategy requires a compute, mesh or amplification shader; choose a compatible transformation')
    if strategy=="thread_groups" and not project["constraints"]["allow_thread_group_change"]:
        raise ValueError("This project forbids changing thread groups")
    return {"task":f"Apply exactly the requested transformation to the selected HLSL {selected_stage} shader. Preserve linked stages, signatures and pipeline state. Return a JSON object with source (complete main file) and changes (explanation). No tools, commands, external includes, new resources or host code.",
            "selected_stage":selected_stage,
            "transformation":STRATEGIES[strategy],"hardware":hardware,"project":project,"source":code,
            "dependencies":dependencies,"previous_feedback":feedback,
            "constraints_note":"Honor numerical and binding constraints even if a faster approximation exists. A speedup is a hypothesis until measured. SIMD wave size is hardware dependent."}
