"""Keep full static resolution and interpreter handling out of the hot loop."""

from pathlib import Path
from textwrap import dedent, indent


def stage_dispatch_warm(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    header = source.with_name("kma_dispatch_warm.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/dispatch_warm.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    text = source.read_text(encoding="utf-8")
    include = '#include "kma_dispatch_warm.h"'
    if include in text:
        return
    dispatch = "void runtime_dispatch_impl(uint32_t target_pc, NdsLinkSlot* linked) {"
    start = text.index(dispatch)
    left = text.index("        const CachedStaticLookup* found = nullptr;", start)
    right = text.index("        if (entering_static) {", left)
    miss = text.index("        if (g_discover_static_misses && static_bios_pc(pc))", right)
    end = text.index("    }\n}\n}  // namespace", miss)
    handoff = text[text.index("        NdsLinkSlot* const offered = linked;", left):
                   text.index("        if (offered && link_enabled()", left)]
    if (text.count(dispatch) != 1 or "linked = nullptr;" not in handoff or
            "runtime_dispatch_miss(target_pc);" not in text[miss:end] or
            '#include "kma_dispatch_fast.h"' not in text):
        raise ValueError("Unexpected Switch dispatcher")
    # Keep one source of truth for the cold path. The original owner of
    # guard_scope stays on the stack for the entire call, including Tier 3.
    prepare = indent(dedent(text[left:right].replace(handoff, "")), "    ")
    fallback = indent(dedent(text[miss:end]), "    ")
    helpers = f"""{include}
__attribute__((noinline)) bool kma_prepare_full(
        StaticGuardScope& guard_scope, const CpuCtx& c, uint32_t pc, bool thumb,
        NdsLinkSlot* offered) {{
{prepare}    return entering_static;
}}

__attribute__((noinline)) void kma_dispatch_unresolved(
        uint32_t target_pc, uint32_t pc, bool thumb) {{
{fallback}}}

"""
    choose = """        if (kma_prepare_warm(guard_scope, c, pc, thumb, offered) ||
            kma_prepare_full(guard_scope, c, pc, thumb, offered)) {"""
    source.write_text(text[:start] + helpers + text[start:left] + handoff + choose +
                      text[right + len("        if (entering_static) {"):miss] +
                      "        return kma_dispatch_unresolved(target_pc, pc, thumb);\n" +
                      text[end:], encoding="utf-8")
