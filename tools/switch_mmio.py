"""Specialize the Switch bus for the hardware accesses seen on Select File."""

from pathlib import Path


MAPPED = """// Only DTCM can shadow this low register window. Wi-Fi starts at
// 04800000 and the video, cartridge and BIOS ranges are disjoint.
static inline bool kma_low_io(uint32_t addr) {
    return addr - 0x04000000u < 0x2000u &&
        !(g_nds_active == NDS_ARM9 && g_cp15.dtcm_enable &&
          addr >= g_cp15.dtcm_base && addr - g_cp15.dtcm_base < g_cp15.dtcm_size);
}

"""

READ = """    // KMA hot registers. Keep side-effecting SPIDATA on its original path.
    if (addr == 0x040001C0u && width == 2u) return g_spicnt;
    if (addr == 0x04000208u) return g_ime[cpu] & m;
    if (addr == 0x04000210u) return g_ie[cpu] & m;
    if (addr == 0x04000214u) return g_if[cpu] & m;
    // The four DMA fill latches are plain memory in the register model.
    if (addr - 0x040000E0u < 16u && width == 4u && !(addr & 3u))
        return io_mem_read(addr, 4u);
"""


def stage_mmio(runner: Path) -> None:
    src = runner / "src"
    bus, io = src / "bus.cpp", src / "io.cpp"
    text = bus.read_text(encoding="utf-8")
    if MAPPED not in text:
        anchor = 'extern "C" uint32_t bus_read_u32_slow('
        if text.count(anchor) != 1 or "nds_native_gx_command(addr, 4u)" not in text:
            raise ValueError("Expected the Switch GX write path")
        text = text.replace(anchor, MAPPED + anchor)
        for width in (2, 4):
            for op in ("read", "write"):
                name = f"bus_{op}_u{8 * width}_slow(uint32_t addr"
                start = text.index(name)
                end = text.index("\n}", start)
                body = text[start:end]
                anchor = f"    if (uint8_t* p = resolve(addr, {width}))"
                if body.count(anchor) != 1:
                    raise ValueError(f"Unexpected Switch bus routine {name}")
                # Insert after the ring on writes and before it on reads.
                # Keep the existing GX write specialization ahead of this.
                if op == "read":
                    fast = f"    if (kma_low_io(addr)) v = static_cast<uint{width * 8}_t>(io_read(addr, {width}));\n"
                else:
                    fast = f"    if (kma_low_io(addr)) io_write(addr, val, {width});\n"
                text = text[:start] + body.replace(anchor, fast + "    else " + anchor.strip()) + text[end:]
        bus.write_text(text, encoding="utf-8")

    text = io.read_text(encoding="utf-8")
    if READ in text:
        return
    start = text.index("uint32_t nds_io_read(uint32_t addr, uint32_t width) {")
    write = text.index("void nds_io_write(uint32_t addr, uint32_t value, uint32_t width) {")
    end = text.index("\n}", write)
    read_body, write_body = text[start:write], text[write:end]
    anchor = "    if (card_register_address(addr) && !card_owned_by(cpu))"
    # Move the write cases intact so IRQ cache updates and FIFO checks
    # retain exactly the same ordering as in the pinned implementation.
    begin = write_body.index("        case 0x04000208:")
    stop = write_body.index("        case 0x04000216:", begin)
    cases = write_body[begin:stop]
    if (cases.count("irq_recompute(cpu);") != 3 or read_body.count(anchor) != 1 or
            write_body.count(anchor) != 1 or "g_spicnt" not in read_body):
        raise ValueError("Unexpected IRQ or SPI register handler")
    irq = "    switch (addr) {\n" + cases + "    }\n"
    write_body = write_body.replace(cases, "").replace(anchor, irq + anchor)
    begin = read_body.index("        case 0x04000208:")
    stop = read_body.index("        case 0x04000216:", begin)
    read_body = (read_body[:begin] + read_body[stop:]).replace(anchor, READ + anchor)
    io.write_text(text[:start] + read_body + write_body + text[end:], encoding="utf-8")
