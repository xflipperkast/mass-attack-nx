"""Build a private Mass Attack Recomp NRO with devkitPro on Linux or WSL."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

from build_runner import (
    apply_bank_compile_patch,
    apply_fullscreen_target_patch,
    apply_live_overlay_patch,
    apply_runner_patch,
    apply_side_by_side_patch,
    apply_window_branding_patch,
    apply_window_scale_patch,
    apply_runtime_menu_patch,
    stage_source,
)
from build_ndsrecomp import ImageSpec, apply_runner_license_patch, emit_bank, find_recompiler, write_spec
from materialize_boot import materialize
from build_switch_deko import stage_deko3d
from switch_arm7_bulk import stage_arm7_bulk
from switch_arm7_blocks import stage_arm7_blocks
from switch_arm7_span import stage_arm7_span
from switch_arm7_service import stage_arm7_service
from switch_arm9_alu import stage_arm9_alu
from switch_arm9_dispatch import stage_arm9_dispatch
from switch_arm9_math import stage_arm9_math
from switch_arm9_memory import stage_arm9_memory
from switch_arm9_service import stage_arm9_service
from switch_arm9_stack import stage_arm9_stack
from switch_arm9_scan import stage_arm9_scan
from switch_arm9_quad import stage_arm9_quad
from switch_arm9_span import stage_arm9_span
from switch_gx_write import stage_gx_write
from switch_audio_output import stage_audio_output
from switch_cpu_slice import stage_cpu_slice
from switch_mmio import stage_mmio
from switch_refill import stage_refill
from switch_preview import stage_preview
from switch_preview_bits import stage_preview_bits
from switch_glyph import stage_glyph, stage_glyph_deadline
from switch_font_row import stage_font_row
from switch_font_clip import stage_font_clip
from switch_font_index import stage_font_index
from switch_font_outer import stage_font_outer
from switch_dispatch_font import stage_dispatch_font
from switch_card_slice import stage_card_slice
from switch_font_profile import stage_font_profile
from switch_poll import stage_poll
from switch_arm7_local import stage_arm7_local
from switch_deadlines import stage_deadlines
from switch_round import stage_round
from switch_device_service import stage_device_service
from switch_device_span import stage_device_span
from switch_dispatch_fast import stage_dispatch_fast
from switch_dispatch_warm import stage_dispatch_warm
from switch_dispatch_parent import stage_dispatch_parent
from switch_frame_profile import stage_frame_profile
from switch_save_audio import stage_save_audio
from switch_save_cpu import stage_save_cpu
from switch_save_dma import stage_save_dma
from switch_save_graphics import stage_save_graphics
from switch_save_guard import stage_save_guard
from switch_save_list import stage_save_list
from switch_save_scheduler import stage_save_scheduler
from switch_save_spi import stage_save_spi

ROOT = Path(__file__).resolve().parents[1]
ROM_SHA1 = "90052239cb1598da0a44ce70d516fb82bd1a83d5"


def run(*arguments: str | Path) -> None:
    subprocess.run([str(argument) for argument in arguments], check=True)


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Pinned ndsrecomp source changed near {old[:110]!r}")
    return text.replace(old, new, 1)


def switch_cpu_build_patch(text: str) -> str:
    text = replace_once(text, "# Every immutable bank is CPU-specific", """# Optimize the generated banks sampled during gameplay on Switch.
foreach(bank IN LISTS TITLE_BANK_SOURCES)
    if(NOT bank MATCHES "_dispatch[.]c$")
        set_property(SOURCE "${bank}" APPEND PROPERTY COMPILE_OPTIONS -include
            "${CMAKE_CURRENT_SOURCE_DIR}/src/kma_switch_bank_runtime.h")
    endif()
    if(bank MATCHES "/kma_arm7_.*[.]c$|/kma_arm9_ov26_.*[.]c$|/kma_arm9_boot_0[3567][.]c$")
        set_property(SOURCE "${bank}" APPEND PROPERTY COMPILE_OPTIONS -O2)
    endif()
endforeach()
set_property(SOURCE src/runtime_arm.cpp src/scheduler.cpp APPEND PROPERTY COMPILE_OPTIONS -O3)

# Every immutable bank is CPU-specific""")
    return replace_once(text, '''set_source_files_properties(${ARM7_BANK_SOURCES}
    PROPERTIES COMPILE_DEFINITIONS "NDS_STATIC_CPU=1")
''', '''set_source_files_properties(${ARM7_BANK_SOURCES}
    PROPERTIES COMPILE_DEFINITIONS "NDS_STATIC_CPU=1")
foreach(bank IN LISTS ARM7_BANK_SOURCES)
    if(NOT bank MATCHES "_dispatch[.]c$")
        set_property(SOURCE "${bank}" APPEND PROPERTY COMPILE_OPTIONS -include
            "${CMAKE_CURRENT_SOURCE_DIR}/src/kma_switch_arm7_fast_timing.h")
    endif()
endforeach()
''')


def switch_dispatch_patch(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    # Keep frame timing and dispatch counts. Skip the per-transfer stopwatch
    # and cache classification in the standard Switch build.
    start = text.index("        // One exclusive dispatch-machinery region")
    end = text.index("        tail.state.pending = false;", start)
    text = text[:start] + text[end:]
    # This staged source may already contain the older desktop patch.
    if "    // KMA shared-overlay dispatch guard\n" in text:
        start = text.index("    // KMA shared-overlay dispatch guard\n")
        end = text.index("    slot = {};\n    slot.pc = pc;", start)
        text = text[:start] + text[end:]
    start = text.index("        // Same construction order and same operations")
    end = text.index("        const CachedStaticLookup* found = nullptr;", start)
    text = text[:start] + text[end:]
    start = text.index("            NdsDispatchCacheRegion cache_region(g_nds_active);")
    end = text.index("            // Refill the offered slot", start)
    text = text[:start] + "            found = lookup_static_cached(c, pc, thumb);\n" + text[end:]
    text = replace_once(text, "        cost_region.close();\n", "")
    source.write_text(text, encoding="utf-8")


def switch_loop_patch(shard: Path, helper_name: str,
                      backedges: tuple[tuple[str, str, str], ...], *, thumb: bool) -> None:
    text = shard.read_text(encoding="utf-8")
    header = f"kma_switch_{helper_name}.h"
    include = f'#include "{header}"\n'
    if include not in text:
        text = replace_once(text, '#include "runtime_arm.h"\n',
                            '#include "runtime_arm.h"\n' + include)
        for pc, target, indent in backedges:
            refill = f"{int(target, 16) | int(thumb):08X}"
            transfer = f"runtime_live_transfer(0x{pc}u, 0x{target}u, NDS_LIVE_TRANSFER_B);"
            old = (f"runtime_tick(g_nds_active == NDS_ARM9 ? arm9_refill_cycles(0x{refill}u) : "
                   f"arm7_refill_cycles(0x{refill}u));\n"
                   f"{indent}if (runtime_unwinding()) return;\n{indent}{transfer}")
            new = (f"const uint32_t refill_cycles = arm9_refill_cycles(0x{refill}u);\n"
                   f"{indent}runtime_tick(refill_cycles);\n"
                   f"{indent}if (runtime_unwinding()) return;\n"
                   f"{indent}kma_batch_{helper_name}(refill_cycles);\n{indent}{transfer}")
            text = replace_once(text, old, new)
        shard.write_text(text, encoding="utf-8")
    helper = (ROOT / "runtime/switch" / f"{helper_name}.h").read_bytes()
    installed = shard.parent / header
    if not installed.is_file() or installed.read_bytes() != helper:
        installed.write_bytes(helper)


CACHE_EDGES = (("0204AAA8", "0204AA9C"), ("0204AAE8", "0204AAD8"), ("0204AAC4", "0204AAB8"))


def switch_cache_patch(shard: Path) -> None:
    original = text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_cache_range.h"\n'
    if include not in text:
        text = replace_once(text, '#include "runtime_arm.h"\n',
                            '#include "runtime_arm.h"\n' + include)
    for pc, target in CACHE_EDGES:
        call = f"kma_batch_cache_range(0x{target}u, refill_cycles)"
        fast = f"if ({call}) goto L_{target};"
        if fast in text:
            continue
        # Upgrade previously batched banks in place when using --reuse-banks.
        refill = f"const uint32_t refill_cycles = arm9_refill_cycles(0x{target}u);"
        if f"{call};" in text:
            text = replace_once(text, f"        {call};\n", "")
            old = refill
        else:
            old = (f"runtime_tick(g_nds_active == NDS_ARM9 ? arm9_refill_cycles(0x{target}u) : "
                   f"arm7_refill_cycles(0x{target}u));")
        tail = (f"\n        if (runtime_unwinding()) return;\n"
                f"        runtime_live_transfer(0x{pc}u, 0x{target}u, NDS_LIVE_TRANSFER_B);")
        if old == refill:
            old += "\n        runtime_tick(refill_cycles);"
        text = replace_once(text, old + tail,
                            f"{refill}\n        {fast}\n        runtime_tick(refill_cycles);" + tail)
    if text != original:
        shard.write_text(text, encoding="utf-8")
    helper = (ROOT / "runtime/switch/cache_range.h").read_bytes()
    installed = shard.parent / "kma_switch_cache_range.h"
    if not installed.is_file() or installed.read_bytes() != helper:
        installed.write_bytes(helper)


def switch_mul64_patch(shard: Path) -> None:
    text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_mul64.h"\n'
    if include not in text:
        text = replace_once(text, '#include "runtime_arm.h"\n',
                            '#include "runtime_arm.h"\n' + include)
        start = "L_02053974:\n"
        text = replace_once(text, start, start + "    if (kma_try_mul64()) goto L_02053988;\n")
        shard.write_text(text, encoding="utf-8")
    helper = (ROOT / "runtime/switch/mul64.h").read_bytes()
    installed = shard.parent / "kma_switch_mul64.h"
    if not installed.is_file() or installed.read_bytes() != helper:
        installed.write_bytes(helper)


def switch_loop_patches(banks: Path) -> None:
    switch_loop_patch(banks / "kma_arm9_ov34_00.c", "cinematic_wait",
                      (("022B6CDA", "022B6CD6", "        "), ("022B6CE2", "022B6CD6", "    ")), thumb=True)
    switch_loop_patch(banks / "kma_arm9_boot_06.c", "card_wait",
                      (("020433EE", "020433D0", "        "),), thumb=True)
    switch_cache_patch(banks / "kma_arm9_boot_07.c")


def build_switch_itcm_bank(rom: Path, work: Path, banks: Path) -> None:
    base, decoded = materialize(rom)
    # The USA ROM's SDK autoload table describes the IRQ code copied into
    # instruction RAM. Keep the guest copy and validate its live bytes.
    table = 0x0206E220 - base
    source = 0x020691A0 - base
    if not 0 <= table <= len(decoded) - 12:
        raise ValueError("Missing USA Mass Attack ITCM autoload record")
    destination, length, _ = struct.unpack_from("<III", decoded, table)
    if destination != 0x01FF8000 or length != 0x5020 or not 0 <= source <= len(decoded) - length:
        raise ValueError("Unexpected USA Mass Attack ITCM autoload record")
    spec = ImageSpec(
        key="arm9_itcm",
        name="Mass Attack ARM9 ITCM",
        bank="kma_arm9_itcm",
        cpu="arm9",
        isa="armv5te",
        base=destination,
        entry=0x01FF8408,
        data=decoded[source:source + length],
        seeds=[
            (0x01FF8000, "arm"),
            (0x01FF83C6, "thumb"),
            (0x01FF8460, "arm"),
            (0x01FF8488, "arm"),
            (0x01FF8598, "arm"),
            (0x01FF85A4, "arm"),
        ],
    )
    compiler = find_recompiler(work / "build")
    if compiler is None:
        raise RuntimeError(f"No static recompiler under {work / 'build'}")
    config, image = write_spec(work, spec)
    emit_bank(compiler, config, image, banks, spec.bank, 2)


def switch_display_patch(frontend: Path) -> None:
    text = frontend.read_text(encoding="utf-8")
    text = replace_once(text, "SDL_Window* create_window(const char* title, int x, int y, int w, int h,",
                        "constexpr int kSwitchWidth = 1280;\nconstexpr int kSwitchHeight = 720;\n\n"
                        "SDL_Window* create_window(const char* title, int x, int y, int w, int h,")
    text = replace_once(text, "    return SDL_CreateWindow(title, x, y, w, h, static_cast<uint32_t>(flags));",
                        "    (void)w;\n    (void)h;\n"
                        "    return SDL_CreateWindow(title, x, y, kSwitchWidth, kSwitchHeight,\n"
                        "                            static_cast<uint32_t>(flags));")
    text = replace_once(text, "    return SDL_SetWindowFullscreen(window, fullscreen_flags(mode)) == 0;",
                        "    // The Switch's single EGL surface already occupies the display.\n"
                        "    (void)mode;\n    return window != nullptr;")
    text = replace_once(text, "    presentation.separate =\n        options.screen_layout == NdsScreenLayout::Separate;\n"
                        "    presentation.side_by_side =\n        options.screen_layout == NdsScreenLayout::SideBySide;",
                        "    presentation.separate = false;\n"
                        "    presentation.side_by_side = options.screen_layout != NdsScreenLayout::Stacked;")
    text = replace_once(text, "    if (options.window_scale || options.window_scale_top ||\n"
                        "        options.window_scale_bottom) {", "    if (presentation.separate) {")
    text = replace_once(text, "            set_render_logical_size(\n"
                        "                presentation.renderers[screen], logical_width,\n"
                        "                logical_height);\n"
                        "#if !defined(NDS_HAVE_SDL3)\n"
                        "            SDL_RenderSetIntegerScale(presentation.renderers[screen],\n"
                        "                                      SDL_TRUE);\n#endif", """            SDL_Renderer* renderer = presentation.renderers[screen];
            if (presentation.side_by_side) {
                // Match MKDS_RE_NX's two full-height panels on the 1280x720 canvas.
                SDL_RenderSetScale(renderer, static_cast<float>(kSwitchWidth) / logical_width,
                                   static_cast<float>(kSwitchHeight) / logical_height);
            } else {
                set_render_logical_size(renderer, logical_width, logical_height);
            }""")
    text = replace_once(text, "    SDL_SetMainReady();", "    SDL_SetMainReady();\n"
                        '    SDL_SetHint(SDL_HINT_TOUCH_MOUSE_EVENTS, "0");\n'
                        "    hidInitializeTouchScreen();")
    text = replace_once(text, "    bool mouse_down = false;", "    bool mouse_down = false;\n"
                        "    bool switch_touch_down = false;")
    text = replace_once(text, "        if (generic_virtual_stylus) {\n            nds_set_touch(", """        HidTouchScreenState touch{};
        bool switch_touch_now = false;
        if (!runtime_menu_open() && hidGetTouchScreenStates(&touch, 1) && touch.count > 0) {
            float x, y;
            if (presentation.side_by_side) {
                const int width = presentation.screen_widths[0] + presentation.screen_widths[1];
                x = touch.touches[0].x * (static_cast<float>(width) / kSwitchWidth);
                y = touch.touches[0].y * (static_cast<float>(kScreenHeight) / kSwitchHeight);
            } else {
                SDL_RenderWindowToLogical(presentation.renderers[0], touch.touches[0].x,
                                          touch.touches[0].y, &x, &y);
            }
            switch_touch_now = x >= stacked_bottom_touch.x &&
                x < stacked_bottom_touch.x + stacked_bottom_touch.width &&
                y >= stacked_bottom_touch.y &&
                y < stacked_bottom_touch.y + stacked_bottom_touch.height;
            if (switch_touch_now) set_touch_from_mouse(x, y, true, stacked_bottom_touch);
        }
        if (switch_touch_down && !switch_touch_now) nds_set_touch(0, 0, false);
        switch_touch_down = switch_touch_now;

        if (generic_virtual_stylus && !switch_touch_down) {
            nds_set_touch(""")
    frontend.write_text(text, encoding="utf-8")


def switch_frame_times_patch(source: Path) -> None:
    shutil.copyfile(ROOT / "runtime/switch/frame_times.h", source.with_name("kma_frame_times.h"))
    text = source.read_text(encoding="utf-8")
    text = replace_once(text, '#include "diagnostics.h"',
                        '#include "diagnostics.h"\n#include "kma_frame_times.h"')
    text = replace_once(text, "    if (g_last_ticks == 0) {\n        g_last_ticks = stats.now_ticks;",
                        "    static KmaFrameTimes intervals;\n"
                        "    if (g_last_ticks == 0) {\n"
                        "        intervals.reset(stats.now_ticks);\n        g_last_ticks = stats.now_ticks;")
    text = replace_once(text, "    if (g_last_ticks != 0) {",
                        "    intervals.record(stats.now_ticks, stats.freq);\n    if (g_last_ticks != 0) {")
    text = replace_once(text, "    write_pc_delta(NDS_PC_HOT_MMIO);",
                        "    write_pc_delta(NDS_PC_HOT_MMIO);\n    intervals.write(g_perf, stats.freq);")
    source.write_text(text, encoding="utf-8")


def switch_patch(framework: Path) -> None:
    """Adapt the pinned runner's platform services without editing the checkout."""
    runner = framework / "runner"
    cmake = runner / "CMakeLists.txt"
    text = cmake.read_text(encoding="utf-8")
    text = replace_once(text, 'if(TITLE_BANK_SOURCES AND NOT MSVC)\n'
                        '    set_source_files_properties(${TITLE_BANK_SOURCES}\n'
                        '        PROPERTIES COMPILE_OPTIONS "-w;-O2;-g0")',
                        'if(TITLE_BANK_SOURCES AND NOT MSVC)\n'
                        '    # Keep devkitA64 memory use bounded on large generated functions.\n'
                        '    set_source_files_properties(${TITLE_BANK_SOURCES}\n'
                        '        PROPERTIES COMPILE_OPTIONS "-w;-O1;-g0")')
    text = replace_once(text, "add_subdirectory(vendor/melonds/net/libslirp EXCLUDE_FROM_ALL)\n", "")
    text = replace_once(text, "    target_compile_options(slirp PRIVATE -w)\n", "")
    text = replace_once(text, "    vendor/melonds/net/Net_Slirp.cpp)", ")")
    text = replace_once(text, "if(CMAKE_DL_LIBS)\n"
                        "    target_link_libraries(nds_runner PRIVATE ${CMAKE_DL_LIBS})\nendif()\n", "")
    text = replace_once(text,
                        "target_link_libraries(nds_runner PRIVATE nds_banks nds_support nds_armv4t slirp)",
                        "target_sources(nds_runner PRIVATE src/switch_main.cpp)\n"
                        "set_property(SOURCE src/main.cpp APPEND PROPERTY COMPILE_DEFINITIONS main=nds_runner_main)\n"
                        "target_link_libraries(nds_runner PRIVATE nds_banks nds_support nds_armv4t)")
    text = switch_cpu_build_patch(text)
    cmake.write_text(text, encoding="utf-8")
    switch_frame_times_patch(runner / "src/diagnostics.cpp")
    shutil.copyfile(ROOT / "runtime/switch/switch_main.cpp", runner / "src/switch_main.cpp")
    shutil.copyfile(ROOT / "runtime/switch/bank_runtime.h", runner / "src/kma_switch_bank_runtime.h")
    shutil.copyfile(ROOT / "runtime/switch/arm7_fast_timing.h", runner / "src/kma_switch_arm7_fast_timing.h")

    io = runner / "src/io.cpp"
    text = replace_once(io.read_text(encoding="utf-8"),
        "uint32_t nds_io_read(uint32_t addr, uint32_t width) {",
        'extern "C" uint32_t kma_switch_card_status(void) {\n'
        '    return card_owned_by(0) ? g_romctrl : 0u;\n}\n\n'
        'uint32_t nds_io_read(uint32_t addr, uint32_t width) {')
    io.write_text(text, encoding="utf-8")

    profile_header = runner / "src/pc_profile.h"
    profile_source = runner / "src/pc_profile.cpp"
    profile_header.write_text(replace_once(profile_header.read_text(encoding="utf-8"),
        "extern const bool g_enabled;", "extern bool g_enabled;"), encoding="utf-8")
    profile_source.write_text(replace_once(profile_source.read_text(encoding="utf-8"),
        "const bool g_enabled = [] {", "bool g_enabled = [] {"), encoding="utf-8")

    wifi = runner / "src/wifi_net.cpp"
    text = wifi.read_text(encoding="utf-8")
    text = replace_once(text, '#include "../vendor/melonds/net/Net_Slirp.h"\n', "")
    text = replace_once(text, "    melonDS::Net_Slirp* slirp_driver = nullptr;\n", "")
    text = replace_once(text, "        if (state->slirp_driver)\n"
                        "            state->slirp_driver->PollHostSockets();\n"
                        "        else if (state->live_driver)",
                        "        if (state->live_driver)")
    start = text.index("    if (g_bridge->slirp_driver) {")
    end = text.index("    const int recv_len =", start)
    text = text[:start] + text[end:]
    start = text.index("            // Wiimmfi M4: when a WFC provider")
    end = text.index("\n        }\n    } else {", start)
    text = text[:start] + (
        '            std::fprintf(stderr, "[wifi_net] slirp is unavailable on Switch\\n");\n'
        '            std::exit(2);'
    ) + text[end:]
    wifi.write_text(text, encoding="utf-8")

    host_info = runner / "src/host_info.cpp"
    text = host_info.read_text(encoding="utf-8")
    text = replace_once(text, "#else\n#include <sys/utsname.h>",
                        "#elif !defined(__SWITCH__)\n#include <sys/utsname.h>")
    text = replace_once(text, "#else\n    const long conf_cores",
                        '#elif defined(__SWITCH__)\n    info.os_name = "Horizon";\n'
                        "#else\n    const long conf_cores")
    host_info.write_text(text, encoding="utf-8")

    frontend = runner / "src/frontend.cpp"
    text = frontend.read_text(encoding="utf-8")
    text = '#include <switch.h>\n\n' + text
    text = replace_once(text, "    while (running) {", "    while (running && appletMainLoop()) {")
    text = replace_once(text, "        case SDL_CONTROLLER_BUTTON_START:\n"
                        "            *input = RECOMP_RUNTIME_UI_INPUT_TOGGLE;",
                        "        case SDL_CONTROLLER_BUTTON_BACK:\n"
                        "            *input = RECOMP_RUNTIME_UI_INPUT_TOGGLE;")
    text = replace_once(text, "        case SDL_CONTROLLER_BUTTON_BACK:\n"
                        "        case SDL_CONTROLLER_BUTTON_B:\n",
                        "        case SDL_CONTROLLER_BUTTON_B:\n")
    text = replace_once(text,
                        "        renderer = SDL_CreateRenderer(window, -1, SDL_RENDERER_SOFTWARE);\n#endif",
                        "        renderer = SDL_CreateRenderer(window, -1, SDL_RENDERER_SOFTWARE);\n"
                        "    SDL_RendererInfo info{};\n"
                        "    if (renderer && SDL_GetRendererInfo(renderer, &info) == 0)\n"
                        '        std::fprintf(stderr, "[sdl] render driver: %s\\n", info.name);\n'
                        "#endif")
    frontend.write_text(text, encoding="utf-8")
    switch_display_patch(frontend)

    save_source = runner / "src/battery_save.cpp"
    text = save_source.read_text(encoding="utf-8")
    text = replace_once(text, "    const std::filesystem::path save_path(path);\n    if (!std::filesystem::exists(save_path, ec)) {",
                        "    std::filesystem::path save_path(path);\n"
                        "    if (!std::filesystem::exists(save_path, ec) && !ec) save_path += \".previous\";\n"
                        "    if (!std::filesystem::exists(save_path, ec)) {")
    text = replace_once(text, """#else
    if (std::rename(temporary.c_str(), save_path.c_str()) != 0) {
        set_error(error, "cannot replace save file: " +
                         std::string(std::strerror(errno)));
        return false;
    }
#endif""", """#else
    // FAT on Switch cannot rename a file over an existing destination.
    auto previous = save_path;
    previous += ".previous";
    if (std::filesystem::exists(save_path, ec) && !ec) {
        std::filesystem::remove(previous, ec);
        if (!ec) std::filesystem::rename(save_path, previous, ec);
    }
    if (!ec) std::filesystem::rename(temporary, save_path, ec);
    if (ec) {
        // The loader can recover the preserved image if publishing failed.
        set_error(error, "cannot replace save file: " + ec.message());
        return false;
    }
#endif""")
    save_source.write_text(text, encoding="utf-8")
    switch_dispatch_patch(runner / "src/runtime_arm.cpp")


def package_switch(sdk: Path, target: Path, rom: Path, app: Path,
                   name: str = "Mass Attack Recomp") -> None:
    app.mkdir(parents=True, exist_ok=True)
    nacp = target / "KMA_NX.nacp"
    run(sdk / "tools/bin/nacptool", "--create", name, "KMA_NX", "0.1.2", nacp)
    run(sdk / "tools/bin/elf2nro", target / "nds_runner.elf", app / "KMA_NX.nro", f"--nacp={nacp}")
    if rom != (app / "game.nds").resolve():
        shutil.copyfile(rom, app / "game.nds")
    (app / "game.toml").write_text(
        f'[game]\nsha1 = "{ROM_SHA1}"\n\n[cartridge]\nsave_type = "flash"\nsave_size = 262144\n'
        '\n[display]\nscreen_layout = "side_by_side"\n',
        encoding="utf-8",
    )
    print(f"Private Switch build: {app}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("--work", type=Path, default=ROOT / "work/switch")
    parser.add_argument("--deps", type=Path, default=ROOT / "third_party")
    parser.add_argument("--jobs", type=int, default=min(10, os.cpu_count() or 1))
    parser.add_argument("--reuse-banks", action="store_true", help="reuse completed ROM recompilation")
    parser.add_argument("--deko3d", action="store_true", help="build the native GPU compositor experiment")
    parser.add_argument("--font-profile", action="store_true",
                        help="record an in-memory trace of the last 8192 frames for text profiling")
    args = parser.parse_args()
    rom, work, deps = args.rom.resolve(), args.work.resolve(), args.deps.resolve()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if not rom.is_file() or hashlib.sha1(rom.read_bytes()).hexdigest() != ROM_SHA1:
        parser.error("Supply the supported USA (TADE) ROM dump")
    sdk = Path(os.environ.setdefault("DEVKITPRO", "/opt/devkitpro"))
    if not (sdk / "cmake/Switch.cmake").is_file():
        parser.error("Install devkitPro switch-dev and the Switch SDL2 portlib")
    if args.deko3d and not all((sdk / path).is_file() for path in
                                ("tools/bin/uam", "libnx/lib/libdeko3d.a")):
        parser.error("The --deko3d build requires devkitPro deko3d and UAM")
    framework_src = deps / "ndsrecomp"
    ui = deps / "recomp-ui"
    if not (framework_src / "external/arm-recomp-core/cmake/ArmRecompCore.cmake").is_file() or not (ui / "src/common/recomp_runtime_ui.c").is_file():
        parser.error("Initialize the pinned ndsrecomp and recomp-ui submodules recursively")

    framework = stage_source(framework_src, work / "framework/ndsrecomp")
    if not args.reuse_banks:
        run(sys.executable, ROOT / "tools/build_ndsrecomp.py", rom,
            "--work", work, "--framework", framework, "--rom-only", "--overlays",
            "--no-captured-banks", "--generator", "Ninja", "--jobs", str(args.jobs),
            "--bank-jobs", str(min(args.jobs, 8)))
    manifest_path = work / "manifest.json"
    if not manifest_path.is_file():
        parser.error("No completed ROM bank build is available")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["rom"]["sha1"] != ROM_SHA1 or not manifest["rom_only"]:
        parser.error("ROM bank manifest must match the supported ROM and FreeBIOS build")
    banks = Path(manifest["generated"])
    build_switch_itcm_bank(rom, work, banks)
    switch_loop_patches(banks)
    switch_mul64_patch(banks / "kma_arm9_boot_07.c")
    stage_arm9_memory(banks)
    stage_arm9_math(banks)
    stage_arm9_service(banks)
    stage_arm7_service(banks)
    stage_save_audio(banks, framework / "runner")

    # Apply the same title dispatch and layout fixes as the desktop runner.
    apply_runner_license_patch(framework)
    apply_runner_patch(framework)
    apply_live_overlay_patch(framework)
    # The pinned runtime already invalidates cached misses using backing-page generations.
    apply_bank_compile_patch(framework)
    apply_fullscreen_target_patch(framework)
    ui = stage_source(ui, work / "framework/recomp-ui")
    apply_runtime_menu_patch(framework, ui)
    apply_window_branding_patch(framework)
    apply_window_scale_patch(framework)
    # Reuse the desktop layout patch, whose window-title anchor uses the
    # long display name. The Switch NACP continues to use the short name.
    frontend = framework / "runner/src/frontend.cpp"
    text = frontend.read_text(encoding="utf-8")
    frontend.write_text(text.replace('"Mass Attack Recomp', '"Kirby Mass Attack Recomp'), encoding="utf-8")
    apply_side_by_side_patch(framework)
    switch_patch(framework)
    stage_device_service(framework / "runner")
    stage_save_dma(framework / "runner")
    stage_save_spi(banks, framework / "runner")
    stage_arm7_bulk(banks)
    stage_arm9_dispatch(banks, framework / "runner/src/runtime_arm.cpp")
    stage_save_list(banks)
    stage_arm9_alu(banks)
    stage_arm9_stack(banks)
    stage_save_cpu(framework / "runner")
    stage_save_guard(framework / "runner")
    stage_save_scheduler(framework / "runner")
    stage_dispatch_fast(framework / "runner")
    stage_frame_profile(framework / "runner")
    stage_arm7_blocks(banks)
    stage_arm9_scan(banks, framework / "runner")
    stage_arm9_quad(banks)
    stage_gx_write(framework / "runner")
    stage_arm7_span(banks)
    stage_arm9_span(banks)
    stage_dispatch_warm(framework / "runner")
    stage_dispatch_parent(framework / "runner")
    if args.deko3d:
        stage_deko3d(framework / "runner", sdk, work)
        stage_save_graphics(framework / "runner")
    stage_device_span(framework / "runner")
    stage_round(framework / "runner")
    stage_cpu_slice(framework / "runner")
    stage_mmio(framework / "runner")
    stage_audio_output(framework / "runner")
    stage_arm7_local(banks, framework / "runner")
    stage_deadlines(framework / "runner")
    stage_poll(framework / "runner")
    stage_refill(framework / "runner")
    stage_preview(framework / "runner")
    stage_card_slice(framework / "runner")
    stage_preview_bits(framework / "runner")
    stage_glyph(framework / "runner")
    stage_glyph_deadline(framework / "runner")
    stage_font_row(framework / "runner")
    stage_font_clip(framework / "runner")
    stage_font_index(framework / "runner")
    stage_font_outer(framework / "runner")
    stage_dispatch_font(framework / "runner")
    if args.font_profile:
        stage_font_profile(framework / "runner")

    target = work / "switch-runner"
    run("cmake", "-S", framework / "runner", "-B", target, "-G", "Ninja",
        f"-DCMAKE_TOOLCHAIN_FILE={sdk / 'cmake/Switch.cmake'}", "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_SUPPRESS_REGENERATION=ON", "-DNDS_BOOTSTRAP_FIRMWARE=ON",
        "-DNDS_SDL_BACKEND=SDL2", "-DNDS_ENABLE_COMPUTE_RENDERER=OFF",
        f"-DNDS_CORE_IPO={'ON' if args.deko3d else 'OFF'}",
        "-DNDS_LEAN_DIAGNOSTICS=ON",
        f"-DNDSRECOMP_COMPILE_JOBS={min(args.jobs, 8)}",
        f"-DNDS_GENERATED_DIR={manifest['platform_generated']}",
        f"-DNDS_TITLE_BANK_DIR={manifest['generated']}",
        f"-DNDS_TITLE_ROM_SHA1={ROM_SHA1}", f"-DNDS_RECOMP_UI_ROOT={ui}")
    run("cmake", "--build", target, "--target", "nds_runner", "--parallel", str(args.jobs))

    sdmc = "deko3d-sdmc" if args.deko3d else "sdmc"
    name = "Mass Attack Recomp (deko3d)" if args.deko3d else "Mass Attack Recomp"
    package_switch(sdk, target, rom, work / sdmc / "switch/KMA_NX", name=name)


if __name__ == "__main__":
    main()
