"""Use one DMA running mask per CPU for the Switch scheduler's stall polls."""

from pathlib import Path


def stage_save_dma(runner: Path) -> None:
    source = runner / "src/io.cpp"
    text = source.read_text(encoding="utf-8")
    if "uint8_t g_dma_running_mask[2] = {};" in text:
        return
    edits = (
        ("    bool running = false;\n", "", 1),
        ("DmaChannel g_dma[2][4] = {};",
         """DmaChannel g_dma[2][4] = {};
// These bits replace the per-channel running flags. Suspended card and
// FIFO transfers retain in_progress while relinquishing the CPU bus.
uint8_t g_dma_running_mask[2] = {};""", 1),
        ("""bool dma_any_running(int cpu) {
    for (const auto& d : g_dma[cpu]) if (d.running) return true;
    return false;
}""", """bool dma_any_running(int cpu) {
    return g_dma_running_mask[cpu] != 0;
}

bool dma_channel_running(int cpu, int ch) {
    return (g_dma_running_mask[cpu] & (1u << ch)) != 0;
}

void dma_set_running(int cpu, int ch, bool running) {
    const uint8_t bit = static_cast<uint8_t>(1u << ch);
    if (running) g_dma_running_mask[cpu] |= bit;
    else g_dma_running_mask[cpu] &= ~bit;
}""", 1),
        ("    std::memset(g_dma, 0, sizeof(g_dma));",
         """    std::memset(g_dma, 0, sizeof(g_dma));
    g_dma_running_mask[0] = g_dma_running_mask[1] = 0;""", 1),
        ("dst.running = src.running ? 1u : 0u;",
         "dst.running = dma_channel_running(cpu, ch) ? 1u : 0u;", 1),
        ("dst.running = src.running != 0;",
         "dma_set_running(cpu, ch, src.running != 0);", 1),
        ("if (d.running ||", "if (dma_channel_running(cpu, ch) ||", 1),
        ("if (!d.running ||", "if (!dma_channel_running(cpu, ch) ||", 1),
        ("d.running = true;", "dma_set_running(cpu, ch, true);", 1),
        # Clear at each original write, including before a reentrant FIFO request.
        ("d.running = false;", "dma_set_running(cpu, ch, false);", 3),
    )
    for old, new, count in edits:
        if text.count(old) != count:
            raise ValueError(f"Unexpected Switch DMA implementation near {old[:80]!r}")
        text = text.replace(old, new)
    source.write_text(text, encoding="utf-8")
