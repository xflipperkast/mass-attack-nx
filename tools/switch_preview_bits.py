"""Batch the guarded Thumb bit reader used by the title preview."""

from pathlib import Path


BRANCH = """static bool kma_preview_branch() {
    // This is a separate dispatch entry. Resolve its own slot through
    // the normal ranked lookup even though both labels share a C body.
    static NdsLinkSlot target{nullptr, 0u, 0x0204060Bu, nullptr};
    if (!link_enabled() || !g_static_guard || g_static_guard->invalidated)
        return false;
    if (!link_slot_ready(&target) ||
        (target.guard && !link_guard_live(static_cast<const LinkGuard*>(target.guard)))) {
        const auto* hit = lookup_static_cached(g_ctx[NDS_ARM9], 0x0204060Au, true);
        if (!hit || hit->fn != kma_arm9_boot_tfunc_020405E0 ||
            hit->validation != g_static_guard->validation)
            return false;
        link_slot_fill(&target, hit);
    }
    return kma_arm9_local_branch(&target, kma_arm9_boot_tfunc_020405E0) != 0;
}

"""


def stage_preview_bits(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_preview_bits.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/preview_bits.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    if BRANCH in text:
        return
    dispatch = "void runtime_dispatch_impl(uint32_t target_pc, NdsLinkSlot* linked) {"
    invoke = """            const bool preview_returned =
                guard_scope.ready == kma_arm9_boot_tfunc_020405E0 && thumb &&
                guard_scope.active.validation && !guard_scope.active.invalidated &&
                guard_scope.active.validation->addr == 0x020405E0u &&
                guard_scope.active.validation->size == 76u &&
                guard_scope.active.page_count == 1u && guard_scope.active.pages[0].cell &&
                kma_preview_bits(pc, guard_scope.active.pages[0].cell);
            if (!preview_returned) guard_scope.invoke();"""
    anchor = "            kma_prepare_full(guard_scope, c, pc, thumb, offered)) {\n"
    if '#include "kma_preview_bits.h"' in text:
        # Also update an incrementally staged runner using the prefix-only helper.
        first = text.index(anchor) + len(anchor)
        old = text[first:text.index("            guard_scope.invoke();", first)]
        if "kma_preview_bits(pc, guard_scope.active.pages[0].cell);" not in old:
            raise ValueError("Unexpected existing preview bit reader")
        text = text.replace(old, "").replace('#include "kma_preview_bits.h"\n', "")
    edits = (
        ('#include "pc_profile.h"', '#include "pc_profile.h"\n#include "kma_preview_bits.h"'),
        (dispatch, BRANCH + dispatch),
        (anchor + "            guard_scope.invoke();", anchor + invoke),
    )
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"Expected Switch warm dispatch near {old[:80]!r}")
        text = text.replace(old, new)
    source.write_text(text, encoding="utf-8")
