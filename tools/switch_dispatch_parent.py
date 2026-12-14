"""Reuse the caller check performed by terminal branches in Switch banks."""

from pathlib import Path


def stage_dispatch_parent(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    marker = "    bool terminal_parent_checked = false;\n"
    if marker in text:
        return

    def replace(old: str, new: str) -> None:
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f"Unexpected dispatch implementation near {old[:64]}")
        text = text.replace(old, new)

    # Keep the rare page walk out of both the branch and return paths. On
    # ARM64 the compiler otherwise duplicates the unrolled loop in each.
    check = """bool guard_generation_changed(const StaticExecutionGuard& guard) {
    if (!guard.validation) return false;
    return !dispatch_pages_live(guard);
}"""
    replace(check, """__attribute__((noinline)) bool guard_pages_changed_slow(
        const StaticExecutionGuard& guard) {
    return !dispatch_pages_live(guard);
}

inline bool guard_generation_changed(const StaticExecutionGuard& guard) {
    if (!guard.validation) return false;
    if (guard.page_count == 1u && guard.pages[0].cell) {
        return guard.mapping_generation != g_busf_mapping_generation ||
               *guard.pages[0].cell != guard.pages[0].generation;
    }
    return guard_pages_changed_slow(guard);
}""")
    refresh = "bool refresh_guard_after_generation_change(StaticExecutionGuard& guard) {"
    replace(refresh, "__attribute__((noinline)) " + refresh)

    pending = "    bool pending = false;\n};\nTailDispatchState* g_tail_dispatch"
    replace(pending, marker + pending)
    replace("        tail.state.pending = false;\n",
            "        tail.state.pending = false;\n        tail.state.terminal_parent_checked = false;\n")
    branch = """        if (!caller || (!caller->invalidated && !guard_generation_changed(*caller))) {
            g_tail_dispatch->target_pc = slot->target_pc & ~1u;"""
    replace(branch, branch + """
            // Generated terminal B sites immediately return. No guest
            // instruction can execute before this iteration unwinds.
            g_tail_dispatch->terminal_parent_checked = true;""")
    # The saved pointer can differ from the dispatch's original caller
    # across unusual nested transfers. Default every scope to a full check.
    replace("    StaticExecutionGuard* saved;\n",
            "    StaticExecutionGuard* saved;\n    bool reuse_parent_check = false;\n")
    replace("        if (saved && !saved->invalidated && guard_generation_changed(*saved) &&",
            """        if (saved && !reuse_parent_check && !saved->invalidated &&
            guard_generation_changed(*saved) &&""")
    handoff = """            target_pc = tail.state.target_pc;
            linked = tail.state.linked;
            continue;"""
    replace(handoff, """            guard_scope.reuse_parent_check = tail.state.terminal_parent_checked &&
                tail.state.caller == guard_scope.saved;
""" + handoff)
    source.write_text(text, encoding="utf-8")
