"""Keep font-specific guard checks out of ordinary Switch dispatches."""

from pathlib import Path


def stage_dispatch_font(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    prepare = """        if (kma_prepare_warm(guard_scope, c, pc, thumb, offered) ||
            kma_prepare_full(guard_scope, c, pc, thumb, offered)) {
"""
    invoke = "            if (!preview_returned) guard_scope.invoke();\n"
    miss = "        return kma_dispatch_unresolved(target_pc, pc, thumb);\n"
    # Keep the original tail handoff shared by all entries, including a
    # reader that returned to its caller without invoking the bank body.
    # Preserve the font hook indentation for incremental staging.
    gate = """        if (!kma_prepare_warm(guard_scope, c, pc, thumb, offered) &&
            !kma_prepare_full(guard_scope, c, pc, thumb, offered))
            return kma_dispatch_unresolved(target_pc, pc, thumb);
        // The font caller and the Thumb bit reader span two code pages.
        if (__builtin_expect(thumb && pc - 0x0203F400u < 0x1400u, 0)) {
"""
    if gate in text:
        return
    if any(text.count(anchor) != 1 for anchor in (prepare, invoke, miss)):
        raise ValueError("Expected warm Switch dispatch and preview reader")
    start = text.index(prepare)
    split = text.index(invoke, start) + len(invoke)
    end = text.index(miss, split)
    hooks = text[start + len(prepare):split]
    tail = text[split:end]
    if "const bool preview_returned =" not in hooks or not tail.startswith(
            "            if (!tail.state.pending) {\n") or not tail.endswith("        }\n"):
        raise ValueError("Unexpected Switch dispatch handoff")
    tail = tail.removesuffix("        }\n")
    # Leave preprocessor directives in column zero.
    tail = "".join(line.removeprefix("    ") for line in tail.splitlines(keepends=True))
    ordinary = "        } else {\n            guard_scope.invoke();\n        }\n"
    source.write_text(text[:start] + gate + hooks + ordinary + tail + text[end + len(miss):],
                      encoding="utf-8")
