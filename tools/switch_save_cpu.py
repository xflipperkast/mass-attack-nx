"""Use the runner's iterative dispatch path for terminal game-bank branches."""

from pathlib import Path


def stage_save_cpu(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    anchor = "struct TailDispatchState {\n"
    parent = "    const StaticExecutionGuard* caller = g_static_guard;\n"
    branch = """extern "C" void runtime_link_branch(NdsLinkSlot* slot) {
    ++g_nds_dispatch_stats[g_nds_active].literal_branch;
    nds_dispatch_tag(NDS_DISPATCH_CLASS_LITERAL_BRANCH);
"""
    handoff = """    // Both title banks emit a return immediately after a linked B.
    // Keep the slot and the regular dispatch loop's slice poll, mode,
    // generation and overlay checks. BL still needs a nested continuation.
    // Keep recursive dispatch if unwinding this frame would revalidate
    // a modified caller before the branch's destination has run.
    if (g_tail_dispatch && g_tail_dispatch->cpu == int(g_nds_active) &&
        !g_tail_dispatch->pending && g_static_guard && g_static_guard->validation &&
        !g_static_guard->invalidated && !g_nds_unwinding &&
        !g_runtime_deep_trace && !g_runtime_live_transfer_trace && !g_insn_hook_armed) {
        const auto* caller = g_tail_dispatch->caller;
        if (!caller || (!caller->invalidated && !guard_generation_changed(*caller))) {
            g_tail_dispatch->target_pc = slot->target_pc & ~1u;
            g_tail_dispatch->linked = slot;
            g_tail_dispatch->pending = true;
            return;
        }
    }
"""
    # stage_dispatch_parent can annotate the successful handoff in place.
    prefix, suffix = handoff.split("            g_tail_dispatch->linked = slot;")
    if (anchor + parent in text and branch + prefix in text and
            "            g_tail_dispatch->linked = slot;" + suffix in text):
        return
    if (text.count(anchor) != 1 or parent in text or
            text.count(branch + "    runtime_dispatch_impl(slot->target_pc & ~1u, slot);") != 1):
        raise ValueError("Unexpected linked branch implementation")
    text = text.replace(anchor, anchor + parent).replace(branch, branch + handoff)
    source.write_text(text, encoding="utf-8")
