"""Cache ARM7 WRAM generation cells in the Switch runner's static guards."""

from pathlib import Path


_CAPTURE = """// WRAMCNT can replace a WRAM window with a different backing whose
// generation counter happens to have the same value. Validate the map
// epoch as well as the page contents before reusing a captured cell.
static uint32_t capture_guard_page(uint32_t page, const uint32_t*& cell) {
    cell = nullptr;
    if (page - 0x02000000u < 0x01000000u && g_busf_main.gen) {
        cell = g_busf_main.gen + ((page & g_busf_main.mask) >> 12u);
    } else if (g_nds_active == NDS_ARM7 && (page >> 24u) == 3u) {
        uint32_t offset = 0u;
        const auto* window = nds_busf_classify(page, &offset);
        if (window && window->data && window->gen)
            cell = window->gen + (offset >> 12u);
    }
    return cell ? *cell : bus_exec_page_generation(page);
}

"""


def stage_save_guard(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    if _CAPTURE in text:
        return

    def replace(old: str, new: str) -> None:
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f"Unexpected static guard implementation near {old[:70]}")
        text = text.replace(old, new)

    # The cache, each literal link and each active caller own independent
    # snapshots. A nested call can displace the caller's cache entry.
    for name in ("StaticExecutionGuard", "alignas(64) CachedStaticLookup", "LinkGuard"):
        start = f"struct {name} {{\n"
        replace(start, start + "    uint64_t mapping_generation = 0u;\n")

    cache = "bool cached_lookup_live(const CachedStaticLookup& cached) {\n"
    replace(cache, _CAPTURE + cache)
    replace("    if (cached.page_count == 0u) return true;",
            """    if (cached.page_count == 0u) return true;
    if (cached.mapping_generation != g_busf_mapping_generation) return false;""")
    replace("""    slot.page_addr[index] = page;
    if (page - 0x02000000u < 0x01000000u && g_busf_main.gen) {
        const uint32_t offset = page & g_busf_main.mask;
        slot.generation_ptr[index] =
            g_busf_main.gen + (offset >> 12u);
        slot.generation[index] = *slot.generation_ptr[index];
    } else {
        slot.generation[index] = bus_exec_page_generation(page);
    }""", """    slot.page_addr[index] = page;
    slot.mapping_generation = g_busf_mapping_generation;
    slot.generation[index] = capture_guard_page(page, slot.generation_ptr[index]);""")

    replace("""        // Main RAM's generation storage is stable for a runtime instance.
        // Keep the exact counter used by the dispatch cache so every nested
        // static return does not resolve the same virtual page again.
        if (page - 0x02000000u < 0x01000000u && g_busf_main.gen) {
            const uint32_t offset = page & g_busf_main.mask;
            guard.generation_ptr[i] =
                g_busf_main.gen + (offset >> 12u);
            guard.generation[i] = *guard.generation_ptr[i];
        } else {
            guard.generation[i] = bus_exec_page_generation(page);
        }""", """        guard.mapping_generation = g_busf_mapping_generation;
        guard.generation[i] = capture_guard_page(page, guard.generation_ptr[i]);""")
    for indent, dest, src in ((4, "guard.", "cached."), (8, "guard.", "hit->"),
                              (12, "active.", "guard->")):
        line = " " * indent + f"{dest}page_count = {src}page_count;"
        replace(line, line + "\n" + " " * indent +
                f"{dest}mapping_generation = {src}mapping_generation;")

    link = "inline bool link_guard_live(const LinkGuard* guard) {\n"
    replace(link, link +
            "    if (guard->mapping_generation != g_busf_mapping_generation) return false;\n")
    changed = """bool guard_generation_changed(const StaticExecutionGuard& guard) {
    if (!guard.validation) return false;
"""
    replace(changed, changed +
            "    if (guard.mapping_generation != g_busf_mapping_generation) return true;\n")
    writes = "    for(uint32_t page=0;page<guard.page_count;++page)"
    replace(writes, """    if (guard.page_count && guard.mapping_generation != g_busf_mapping_generation)
        return true;
""" + writes)
    replace("""    if (!validation_identity_live(guard.validation)) return false;
    for (uint32_t i = 0; i < guard.page_count; ++i) {
        guard.generation[i] = guard.generation_ptr[i]
            ? *guard.generation_ptr[i]
            : bus_exec_page_generation(guard.page_addr[i]);
    }""", """    if (!validation_identity_live(guard.validation)) return false;
    guard.mapping_generation = g_busf_mapping_generation;
    for (uint32_t i = 0; i < guard.page_count; ++i)
        guard.generation[i] = capture_guard_page(guard.page_addr[i], guard.generation_ptr[i]);""")
    source.write_text(text, encoding="utf-8")
