"""Reuse a published ARM9 fetch class on same-page branches."""

from pathlib import Path


def stage_refill(runner: Path) -> None:
    path = runner / "src/bus.cpp"
    text = path.read_text(encoding="utf-8")
    latch = "Arm9CodeTiming arm9_latch_code_timing(uint32_t addr) {\n"
    hit = """    // The published shift is the current region latch. A matching
    // page and generation prove the lookup would produce the same latch.
    // Re-evaluate the ITCM override, which can end inside this page.
    if (g_arm9_code_pub_gen == g_cp15_timing_generation &&
        g_arm9_code_timing.page == (addr & ~0xFFFu) &&
        g_arm9_code_timing.cp15_generation == g_arm9_code_pub_gen &&
        g_arm9_code_timing.timing == g_arm9_region_code_timing)
        return addr < g_arm9_itcm_code_limit ? Arm9CodeTiming::Itcm
                                             : g_arm9_region_code_timing;
"""
    if latch + hit in text:
        return
    if text.count(latch + "    g_arm9_region_code_timing = arm9_code_timing(addr);") != 1:
        raise ValueError("Unexpected ARM9 refill implementation")
    path.write_text(text.replace(latch, latch + hit), encoding="utf-8")
