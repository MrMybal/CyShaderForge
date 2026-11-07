"""Small, reusable, single-transformation prompts. No guaranteed speedup."""

STRATEGIES = {
    "memory_access": "Reorganize buffer/texture accesses for locality and coalescing. Preserve every binding, format and output.",
    "data_reuse": "Reuse values already loaded by a thread to reduce duplicate memory reads.",
    "shared_memory": "Try groupshared storage to reuse data between threads. Keep barriers uniform and handle partial groups safely.",
    "work_partition": "Change how work is partitioned among threads without changing output coverage or introducing data races.",
    "thread_groups": "Try one alternative numthreads layout within the reported backend/device dimensions, invocation and shared-memory limits. Preserve coverage.",
    "loop_unroll": "Change the unrolling of one loop. Preserve arithmetic semantics and bounds checks.",
    "redundant_math": "Remove redundant calculations without changing precision, operation permissions or integer overflow semantics.",
    # Engine-generated Material/pixel code: DXC already folds most syntactic
    # redundancy, so these target what the optimizer cannot prove by itself.
    "texture_fetch_reduction": "Remove, merge or reuse texture and buffer fetches: identical coordinates sampled twice, channels of one texture fetched separately, samples whose result is unused or multiplied by zero on every tested path. Preserve sampler state, mip/LOD selection and implicit derivatives.",
    "branch_restructuring": "Restructure control flow: early-out on conditions that are uniform for the draw, hoist invariant work out of loops and branches, or replace short branches by select. Preserve the result on every path, including NaN and boundary inputs.",
    "uniform_specialization": "Specialize one code path for a declared constant case (a static switch, a parameter fixed at zero/one, a disabled feature), removing work that cannot affect the output in that case. State the exact specialized values in 'changes'; the host must route only matching cases to this variant.",
    "precision_reduction": "Use half/min16float for intermediate values whose range and error stay within the declared tolerances. Keep inputs, outputs and accumulations that need float32 range unchanged.",
    "math_approximation": "Replace one costly transcendental or division with a cheaper approximation whose error stays within the declared absolute/relative tolerances on the whole input domain.",
}

COMPUTE_ONLY = ("shared_memory", "thread_groups", "work_partition")


def unavailable(project, strategy):
    """Why a strategy cannot apply to this project, or None when it can."""
    from .pipeline import stage

    selected = stage(project['source'])
    constraints = project.get("constraints", {})
    comparison = project.get("comparison", {})
    if strategy not in STRATEGIES:
        return "Unknown optimization strategy"
    if selected not in ('compute', 'mesh', 'amplification') and strategy in COMPUTE_ONLY:
        return 'This strategy requires a compute, mesh or amplification shader; choose a compatible transformation'
    if strategy == "thread_groups" and not constraints.get("allow_thread_group_change"):
        return "This project forbids changing thread groups"
    if strategy == "precision_reduction" and not constraints.get("allow_precision_change"):
        return "This project forbids precision changes; set constraints.allow_precision_change with suitable tolerances"
    if strategy == "math_approximation" and not (
        comparison.get("absolute", 0) > 0 or comparison.get("relative", 0) > 0
    ):
        return "Exact comparison (zero tolerances) leaves no room for an approximation"
    return None


def applicable(project):
    return [s for s in STRATEGIES if unavailable(project, s) is None]


def build_prompt(project, code, hardware, strategy, feedback, dependencies, target=None):
    from .pipeline import stage

    selected_stage = stage(project['source'])
    reason = unavailable(project, strategy)
    if reason:
        raise ValueError(reason)
    prompt = {
        "task": f"Apply exactly the requested transformation to the selected HLSL {selected_stage} shader. Preserve linked stages, signatures and pipeline state. Return a JSON object with source (complete main file) and changes (explanation). No tools, commands, external includes, new resources or host code.",
        "selected_stage": selected_stage,
        "transformation": STRATEGIES[strategy],
        "hardware": hardware,
        "project": project,
        "source": code,
        "dependencies": dependencies,
        "previous_feedback": feedback,
        "constraints_note": "Honor numerical and binding constraints even if a faster approximation exists. A speedup is a hypothesis until measured. SIMD wave size is hardware dependent. A change that compiles to the same program as an earlier variant is detected and is not benchmarked again.",
    }
    if target:
        from .targets import guidance

        prompt["target"] = guidance(target, selected_stage)
    return prompt
