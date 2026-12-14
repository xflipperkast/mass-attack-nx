"""Use the live device deadlines for common Switch scheduler polls."""

import re
from pathlib import Path

INCLUDE = '#include "kma_deadlines.h"'


def _replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Unexpected device deadline source near {old[:80]!r}")
    return text.replace(old, new)


def _io(text: str) -> str:
    text = _replace(text, """    return std::min(std::min(g_card_deadline, g_spi_deadline),
                    std::min(g_auxspi_deadline,
                             std::min(g_div_deadline, g_sqrt_deadline)));""",
                    "    return kma_one_shots.next();")
    for slot in ("card", "spi", "auxspi", "div", "sqrt"):
        name = f"g_{slot}_deadline"
        text = _replace(text, f"uint64_t {name} = UINT64_MAX;", "")
        # Every slot is written by scheduling, reset, delivery and state
        # restore. Any new assignment must also pass through set().
        text, changes = re.subn(rf"\b{name} = ([^;]+);",
                                rf"kma_one_shots.set(KmaOneShots::{slot}, \1);", text)
        if changes != 4:
            raise ValueError(f"Unexpected writes to {name}")
        text = re.sub(rf"\b{name}\b", f"kma_one_shots.get(KmaOneShots::{slot})", text)
    return _replace(text, """    nds_tick_spu(now);
    nds_wifi_run_events(now);""", """    if (kma_mix_count < now / 1024u) nds_tick_spu(now);
    if (auto* clock = kma_wifi_clock) {
        if (clock->HasPendingEvent() && clock->PendingEventTime() <= now)
            nds_wifi_run_events(now);
        else
            clock->CurrentSystemTimestamp = now;
    }""")


def stage_deadlines(runner: Path) -> None:
    src = runner / "src"
    header = src / "kma_deadlines.h"
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/deadlines.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    for name in ("io.cpp", "scheduler.cpp", "wifi_net.cpp", "spu.cpp"):
        path = src / name
        text = path.read_text(encoding="utf-8")
        if INCLUDE in text:
            continue
        if name in ("io.cpp", "scheduler.cpp"):
            text = _replace(text, '#include "kma_round.h"',
                            '#include "kma_round.h"\n#include "NDS.h"\n' + INCLUDE)
            if name == "io.cpp":
                text = _io(text)
            else:
                text = _replace(text, """    return std::min(nds_next_system_event_time(),
                    std::min(nds_wifi_next_event_time(),
                             std::min(synth, periodic)));""",
                                """    const auto* clock = kma_wifi_clock;
    const uint64_t wifi = clock && clock->HasPendingEvent()
        ? clock->PendingEventTime() : UINT64_MAX;
    return std::min(kma_one_shots.next(), std::min(wifi, std::min(synth, periodic)));""")
        elif name == "wifi_net.cpp":
            text = _replace(text, '#include "wifi_net.h"', '#include "wifi_net.h"\n' + INCLUDE)
            attach = "    g_bridge->wifi = std::make_unique<melonDS::Wifi>(g_bridge->nds);"
            text = _replace(text, attach, attach + "\n    kma_wifi_clock = &g_bridge->nds;")
            text = _replace(text, "    g_bridge.reset();",
                            "    kma_wifi_clock = nullptr;\n    g_bridge.reset();")
        else:
            text = _replace(text, '#include "spu.h"', '#include "spu.h"\n' + INCLUDE)
            text = _replace(text, "uint64_t g_mix_count = 0;\n", "")
            text = text.replace("g_mix_count", "kma_mix_count")
        path.write_text(text, encoding="utf-8")
