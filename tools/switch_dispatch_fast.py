"""Specialize the staged Switch dispatcher for one-page validated banks."""

from pathlib import Path


def stage_dispatch_fast(runner: Path) -> None:
    """Run after stage_save_guard, which binds cells to the bus map epoch."""
    source = runner / "src/runtime_arm.cpp"
    original = text = source.read_text(encoding="utf-8")
    include = '#include "kma_dispatch_fast.h"'
    helper = Path(__file__).resolve().parents[1] / "runtime/switch/dispatch_fast.h"
    dest = source.with_name("kma_dispatch_fast.h")

    def replace(old: str, new: str) -> None:
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f"Unexpected Switch dispatch code near {old[:64]}")
        text = text.replace(old, new)

    def block(start: str, end: str, new: str) -> None:
        begin = text.index(start)
        replace(text[begin:text.index(end, begin)], new)

    if include not in text:
        if "static uint32_t capture_guard_page(" not in text:
            raise ValueError("stage_save_guard must run before stage_dispatch_fast")
        block("struct StaticExecutionGuard {", "StaticExecutionGuard* g_static_guard",
              include + "\n")
        arrays = """    uint32_t page_addr[4]{};
    uint32_t generation[4]{};
    const uint32_t* generation_ptr[4]{};
"""
        if text.count(arrays) != 2:
            raise ValueError("Expected page storage in cache and link guards")
        text = text.replace(arrays, "    DispatchPage pages[4]{};\n")
        # Tags and the first page now share one cache line. Keep the existing
        # 128-byte stride and the cache's four-page dependency capacity.
        replace("""    uint32_t pc = 0u;
    DispatchPage pages[4]{};
""", "    uint32_t pc = 0u;\n")
        replace("""    uint8_t occupied = 0u;
};""", """    uint8_t occupied = 0u;
    DispatchPage pages[4]{};
};
static_assert(offsetof(CachedStaticLookup, pages) + sizeof(DispatchPage) <= 64u);""")
        block("    guard = {};\n    if (!cached.validation)", "    return true;\n}",
              """    if (!cached.validation) {
        guard = {};
        return true;
    }
    if (cached.page_count == 0u || cached.page_count > 4u)
        return arm_static_guard(cached.validation, guard);
    guard.capture(cached);
""")
        block("        if (guard) {\n            active.validation", "        g_static_guard =",
              "        if (guard) active.capture(*guard);\n")
        block("            guard.page_addr[i] = hit->", "        }\n        slot->guard",
              "            guard.pages[i] = hit->pages[i];\n")
        block("    if (cached.mapping_generation !=", "\n}",
              "    return dispatch_pages_live(cached);")
        block("    if (guard->mapping_generation !=", "\n}",
              "    return dispatch_pages_live(*guard);")
        block("    if (guard.mapping_generation !=", "\n}",
              "    return !dispatch_pages_live(guard);")
        for owner, index in (("slot", "index"), ("guard", "i")):
            replace(f"{owner}.page_addr[i] == page", f"{owner}.pages[i].addr == page")
            page = f"{owner}.pages[{index}]"
            replace(f"{owner}.page_addr[{index}] = page", f"{page}.addr = page")
            replace(f"{owner}.generation[{index}] = capture_guard_page(page, "
                    f"{owner}.generation_ptr[{index}]);",
                    f"{page}.generation = capture_guard_page(page, {page}.cell);")
        replace("guard.generation_ptr[page]", "guard.pages[page].cell")
        replace("guard.generation[i] = capture_guard_page(guard.page_addr[i], guard.generation_ptr[i]);",
                "guard.pages[i].generation = capture_guard_page(guard.pages[i].addr, guard.pages[i].cell);")

        # Keep the miss path's candidate search and validation frame out of
        # warm lookup callers. The Tier 3 selector remains outside this helper.
        lookup = "const CachedStaticLookup* lookup_static_cached_impl("
        slow = """const CachedStaticLookup* resolve_dispatch_miss(
    const CpuCtx& c, uint32_t pc, bool thumb, CachedStaticLookup& slot)"""
        replace(lookup, "__attribute__((noinline)) " + slow + ";\n\ninline " + lookup)
        miss = "    ++g_nds_dispatch_stats[g_nds_active].cache_slow_lookup;"
        replace(miss, "    return resolve_dispatch_miss(c, pc, thumb, slot);\n}\n\n" +
                slow + " {\n" + miss)
        # Serial zero is the static-bank sentinel in live_overlay.cpp.
        replace("live_overlay_note_cached_hit(slot.live_bank_serial);",
                "if (slot.live_bank_serial) live_overlay_note_cached_hit(slot.live_bank_serial);")
        for guard in ("guard", "link_guard"):
            replace(f"live_overlay_note_cached_hit({guard} ? {guard}->serial : 0u);",
                    f"if ({guard} && {guard}->serial) live_overlay_note_cached_hit({guard}->serial);")

    data = helper.read_bytes()
    if not dest.exists() or dest.read_bytes() != data:
        dest.write_bytes(data)
    if text != original:
        source.write_text(text, encoding="utf-8")
