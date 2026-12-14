"""Stage the optional deko3d backend for the pinned Switch runner."""

from pathlib import Path
import subprocess


def stage(path: Path, edits: list[tuple[str, str]]) -> None:
    original = path.read_text(encoding="utf-8")
    for old, new in edits:
        if original.count(old) != 1:
            raise ValueError(f"Pinned ndsrecomp source changed near {old[:100]!r}")
        original = original.replace(old, new, 1)
    path.write_text(original, encoding="utf-8")


def stage_deko3d(runner: Path, sdk: Path, work: Path) -> None:
    src = Path(__file__).resolve().parents[1] / "runtime/switch/deko3d"
    shader = work / 'compose.dksh'
    subprocess.run([sdk / "tools/bin/uam", "-s", "comp", "-o", shader, src / "compose.comp.glsl"], check=True)
    data = shader.read_bytes()
    (runner / 'src/KmaDekoShader.h').write_text(
        'inline constexpr unsigned char KmaComposeShader[] = {\n' +
        '\n'.join('    ' + ', '.join(f'0x{x:02x}' for x in data[i:i+16]) + ','
                  for i in range(0, len(data), 16)) + '\n};\n', encoding='utf-8')
    for path in ('KmaDeko.h', 'KmaDeko.cpp', 'KmaDekoTiles.inc'):
        (runner / 'src' / path).write_bytes((src / path).read_bytes())

    stage(runner / 'CMakeLists.txt', [(
        'target_link_libraries(nds_runner PRIVATE nds_banks nds_support nds_armv4t)',
        'target_sources(nds_runner PRIVATE src/KmaDeko.cpp)\n'
        'target_link_libraries(nds_runner PRIVATE nds_banks nds_support nds_armv4t deko3d)',
    )])

    stage(runner / 'src/gpu2d.cpp', [
        ('#include "gpu2d.h"', '#include "gpu2d.h"\n#include "KmaDeko.h"'),
        ('std::array<std::array<Frame, 2>, 2> g_fb{}; // [buffer][screen], 0xFFRRGGBB',
         '''std::array<std::array<Frame, 2>, 2> g_fb{}; // [buffer][screen], 0xFFRRGGBB
std::array<Frame, 2> g_deko_cpu{};
bool g_deko_enabled = false;'''),
        ('// ---- Per-line latch and per-render scratch', '''uint32_t pack_layer(const Pixel& pixel) {
    const uint32_t color = pixel.color;
    return (color & 63u) | ((color >> 2u) & (63u << 6u)) |
           ((color >> 4u) & (63u << 12u)) |
           (uint32_t{pixel.target} << 18u) | (uint32_t{pixel.alpha} << 24u);
}

uint32_t unpack_color(uint32_t color) {
    return (color & 63u) | ((color << 2u) & (63u << 8u)) |
           ((color << 4u) & (63u << 16u));
}

void pack_blend(uint32_t& a, uint32_t& b, const Pixel& top,
                const Pixel& below, bool effects) {
    a = pack_layer(top);
    b = (pack_layer(below) & 0x00ffffffu) |
        (uint32_t{top.alpha5} << 24u) | (uint32_t{effects} << 29u);
}

void enable_blend(KmaDekoScreen& layers, unsigned y, const Unit& u) {
    layers.modes[y] = 1u | ((u.master_bright >> 14u) << 1u) |
                      (std::min<uint32_t>(16u, u.master_bright & 31u) << 8u);
    layers.blends[y] = u.bldcnt | (uint32_t{u.eva} << 16u) |
                       (uint32_t{u.evb} << 21u) | (uint32_t{u.evy} << 26u);
}

uint32_t deko_cpu_tile_pixel(const KmaDekoScreen& screen, const Unit& u,
                            unsigned x, unsigned y);

const Frame& cpu_deko_frame(unsigned buffer, unsigned screen) {
    if (!g_deko_enabled) return g_fb[buffer][screen];
    const KmaDekoScreen& layers = kma_deko_frame(buffer)[screen];
    const Frame& source = layers.front;
    Frame& output = g_deko_cpu[screen];
    for (unsigned y = 0; y < KmaDekoHeight; ++y) {
        const unsigned offset = y * KmaDekoWidth;
        if (!(layers.modes[y] & 1u)) {
            std::copy_n(source.data() + offset, KmaDekoWidth, output.data() + offset);
            continue;
        }
        const uint32_t control = layers.blends[y];
        const uint32_t mode = layers.modes[y];
        const uint32_t strength = (mode >> 8u) & 31u;
        Unit u{};
        u.bldcnt = static_cast<uint16_t>(control);
        u.eva = (control >> 16u) & 31u;
        u.evb = (control >> 21u) & 31u;
        u.evy = (control >> 26u) & 31u;
        for (unsigned x = 0; x < KmaDekoWidth; ++x) {
            const unsigned i = offset + x;
            const uint32_t a = source[i], b = layers.below[i];
            const Pixel top{unpack_color(a), uint8_t((a >> 18u) & 63u),
                            uint8_t(a >> 24u), 0, 0, true, uint8_t((b >> 24u) & 31u)};
            const Pixel below{unpack_color(b), uint8_t((b >> 18u) & 63u), 0, 0, 0, true};
            uint32_t result = mode & KmaDekoTileMode
                ? deko_cpu_tile_pixel(layers, u, x, y)
                : compose(u, top, below, (b & (1u << 29u)) != 0u);
            if ((mode & 6u) == 2u) result = brighten(result, strength, 0u);
            if ((mode & 6u) == 4u) result = darken(result, strength, 15u);
            output[i] = to_rgb32(result);
        }
    }
    return output;
}

// ---- Per-line latch and per-render scratch'''),
        ('const uint32_t* line3d, bool bg0_3d, uint32_t* out,\n                   LineScratch& sc)',
         'const uint32_t* line3d, bool bg0_3d, uint32_t* out,\n                   LineScratch& sc, uint32_t* gpu_below = nullptr)'),
        ('        out[x] = compose(u, top, below, (window_mask & 0x20u) != 0u);',
         '''        const bool effects = (window_mask & 0x20u) != 0u;
        if (gpu_below) pack_blend(out[x], gpu_below[x], top, below, effects);
        else out[x] = compose(u, top, below, effects);'''),
        ('void render_engine_line(LineJob& job, int engine, LineScratch& sc) {',
         '''#include "KmaDekoTiles.inc"

void render_engine_line(LineJob& job, int engine, LineScratch& sc) {'''),
        ('''    Frame& fb = g_fb[job.buffer][job.screen[engine]];
    uint32_t* const dst = fb.data() + y * 256;''', '''    const unsigned screen = job.screen[engine];
    KmaDekoScreen* layers = g_deko_enabled ? &kma_deko_frame(job.buffer)[screen] : nullptr;
    Frame& fb = layers ? layers->front : g_fb[job.buffer][screen];
    uint32_t* const dst = fb.data() + y * 256;
    if (layers) layers->modes[y] = 0;'''),
        ('        const uint32_t* const line3d = (engine == 0) ? job.line3d : nullptr;',
         '''        const uint32_t* const line3d = (engine == 0) ? job.line3d : nullptr;
        // Guest capture needs the finished pixels at this scanline, so this
        // mode keeps the synchronous, CPU composition used by the DS renderer.
        if (layers && mode == 1u && !cap) {
            enable_blend(*layers, y, u);
            compose_line6(engine, y, u, palette, oam, vram, line3d, bg0_3d,
                          dst, sc, layers->below.data() + y * 256);
            return;
        }'''),
        ('    if (line_general_path(u, engine, bg0_3d, cap)) {',
         '''    if (layers && mode == 1u && !cap && deko_tiles_enabled()) {
        deko_prepare_tile_line(*layers, job, engine, sc);
        if (deko_tiles_validate() && (y == 0 || y == 71 || y == 151)) {
            const uint32_t* line3d = engine == 0 ? job.line3d : nullptr;
            compose_line6(engine, y, u, palette, oam, vram, line3d,
                          bg0_3d, sc.comp6.data(), sc);
            for (unsigned x = 0; x < KmaDekoWidth; ++x) {
                if (sc.comp6[x] == deko_cpu_tile_pixel(*layers, u, x, y)) continue;
                std::fprintf(stderr, "[deko3d] tile decode mismatch engine %d at %u,%d\\n", engine, x, y);
                break;
            }
        }
        return;
    }
    if (line_general_path(u, engine, bg0_3d, cap)) {'''),
        ('    if (profiling()) ++sc.text_lines[engine][bg_count];\n    for(int x=0;x<256;++x){',
         '''    if (profiling()) ++sc.text_lines[engine][bg_count];
    if (layers) enable_blend(*layers, y, u);
    for(int x=0;x<256;++x){'''),
        ('        uint32_t c=compose(u,top,below);',
         '''        if (layers) {
            pack_blend(dst[x], layers->below[y * 256 + x], top, below, true);
            continue;
        }
        uint32_t c=compose(u,top,below);'''),
        ('''    for (auto& buffers : g_fb)
        for (auto& frame : buffers)
            frame.fill(0xFFFFFFFFu);''', '''    for (unsigned buffer = 0; buffer < 2; ++buffer) {
        for (auto& frame : g_fb[buffer]) frame.fill(0xFFFFFFFFu);
        if (g_deko_enabled) {
            kma_deko_wait_write(buffer);
            for (auto& screen : kma_deko_frame(buffer)) {
                screen.front.fill(0xFFFFFFFFu);
                screen.modes.fill(0);
            }
        }
    }'''),
        ('''    for (auto& buffers : g_fb)
        for (auto& frame : buffers)
            frame.fill(0u);''', '''    for (unsigned buffer = 0; buffer < 2; ++buffer) {
        for (auto& frame : g_fb[buffer]) frame.fill(0u);
        if (g_deko_enabled) {
            kma_deko_wait_write(buffer);
            for (auto& screen : kma_deko_frame(buffer)) {
                screen.front.fill(0u);
                screen.modes.fill(0);
            }
        }
    }'''),
        ('''    for (const auto& buffers : g_fb)
        for (const auto& frame : buffers)
            out->framebuffers.insert(out->framebuffers.end(),
                                     frame.begin(), frame.end());''',
         '''    for (unsigned buffer = 0; buffer < 2; ++buffer) {
        for (unsigned screen = 0; screen < 2; ++screen) {
            const Frame& frame = cpu_deko_frame(buffer, screen);
            out->framebuffers.insert(out->framebuffers.end(), frame.begin(), frame.end());
        }
    }'''),
        ('    g_front = in.front;', '''    if (g_deko_enabled) {
        for (unsigned buffer = 0; buffer < 2; ++buffer) {
            kma_deko_wait_write(buffer);
            for (unsigned screen = 0; screen < 2; ++screen) {
                auto& layers = kma_deko_frame(buffer)[screen];
                layers.front = g_fb[buffer][screen];
                layers.modes.fill(0);
            }
        }
    }
    g_front = in.front;'''),
        ('    g_front ^= 1;\n}', '''    g_front ^= 1;
    // The previous front becomes the next CPU write buffer at the flip.
    if (g_deko_enabled) kma_deko_wait_write(g_front ^ 1);
}'''),
        ('    return g_fb[g_front][screen & 1].data();\n}', '''    return cpu_deko_frame(g_front, screen & 1).data();
}

void nds_gpu2d_deko_enable(bool enabled) {
    if (g_deko_enabled == enabled) return;
    drain_pool(NDS_GPU2D_FENCE_FRAME);
    for (unsigned buffer = 0; buffer < 2; ++buffer) {
        kma_deko_wait_write(buffer);
        for (unsigned screen = 0; screen < 2; ++screen) {
            if (enabled) {
                auto& layers = kma_deko_frame(buffer)[screen];
                layers.front = g_fb[buffer][screen];
                layers.modes.fill(0);
            } else {
                g_fb[buffer][screen] = cpu_deko_frame(buffer, screen);
            }
        }
    }
    g_deko_enabled = enabled;
}

unsigned nds_gpu2d_deko_front() {
    drain_pool(NDS_GPU2D_FENCE_PRESENT);
    return g_front;
}'''),
    ])

    stage(runner / 'src/frontend.cpp', [
        ('#include "gpu2d.h"', '#include "gpu2d.h"\n#include "KmaDeko.h"'),
        ('    bool gl_top = false;', '    bool gl_top = false;\n    bool deko = false;'),
        ('void destroy_presentation(FrontendPresentation& presentation) {',
         '''void destroy_presentation(FrontendPresentation& presentation) {
    if (presentation.deko) {
        nds_gpu2d_deko_enable(false);
        kma_deko_close();
        presentation.deko = false;
    }'''),
        ('    presentation.windows[0] = create_window(',
         '''    if (allow_gl_top && std::getenv("KMA_DEKO_RENDERER") &&
        !options.adaptive_screens && options.internal_resolution == 1u &&
        presentation.sample_scale == 1 &&
        options.frame_interpolation != NdsFrameInterpolation::Blend && kma_deko_open()) {
        presentation.deko = true;
        nds_gpu2d_deko_enable(true);
        return true;
    }
    presentation.windows[0] = create_window('''),
        ('        (SDL_GetWindowFlags(presentation.windows[0]) &\n         SDL_WINDOW_INPUT_FOCUS) != 0,',
         '        presentation.deko || (SDL_GetWindowFlags(presentation.windows[0]) &\n         SDL_WINDOW_INPUT_FOCUS) != 0,'),
        ('            SDL_SetWindowTitle(presentation.windows[0],\n                               top_title.c_str());',
         '            if (presentation.windows[0])\n                SDL_SetWindowTitle(presentation.windows[0], top_title.c_str());'),
        ('''            } else {
                SDL_RenderWindowToLogical(presentation.renderers[0], touch.touches[0].x,''',
         '''            } else if (presentation.deko) {
                x = (touch.touches[0].x - 400.0f) * (256.0f / 480.0f);
                y = touch.touches[0].y * (384.0f / 720.0f);
            } else {
                SDL_RenderWindowToLogical(presentation.renderers[0], touch.touches[0].x,'''),
        ('PresentationTicks present_screens(FrontendPresentation& presentation,',
         '''const uint32_t* deko_notice_overlay(const char* notice) {
    if (!notice || !*notice) return nullptr;
    static std::array<uint32_t, KmaDekoPixels> pixels;
    std::copy_n(nds_gpu2d_framebuffer(1), pixels.size(), pixels.data());
    if (notice && *notice) {
        constexpr int left = 5, top = 147, width = 246, height = 44;
        for (int row = top; row < top + height; ++row)
            std::fill_n(pixels.data() + row * 256 + left, width, 0xff0a0a0au);
        int row = 0, col = 0;
        for (const char* c = notice; *c && row < 5; ++c) {
            if (*c == '\\n' || col == 40) {
                ++row;
                col = 0;
                if (*c == '\\n') continue;
                if (row == 5) break;
            }
            const char* glyph = notice_glyph(*c);
            for (int gy = 0; gy < 7; ++gy)
                for (int gx = 0; gx < 5; ++gx)
                    if (glyph[gy * 5 + gx] == '1')
                        pixels[(top + 2 + row * 8 + gy) * 256 + left + 3 + col * 6 + gx] = 0xffffffffu;
            ++col;
        }
    }
    return pixels.data();
}

PresentationTicks present_screens(FrontendPresentation& presentation,'''),
        ('    PresentationTicks ticks{};\n    if (presentation.gl_top) {',
         '''    PresentationTicks ticks{};
    if (presentation.deko) {
        const uint32_t* const overlays[2]{
            runtime_ui && recomp_runtime_ui_is_open(runtime_ui)
                ? runtime_menu_overlay(runtime_ui, nds_gpu2d_framebuffer(0), 256, 192) : nullptr,
            deko_notice_overlay(savestate_notice),
        };
        KmaDekoStylus stylus;
        if (virtual_stylus_visible) {
            stylus.x = std::lround(virtual_stylus_x);
            stylus.y = std::lround(virtual_stylus_y);
        }
        KmaDekoTimings timing{};
        ticks.ok = kma_deko_present(nds_gpu2d_deko_front(), presentation.side_by_side, overlays, stylus, timing);
        ticks.upload = timing.upload;
        ticks.draw = timing.draw;
        ticks.swap = timing.swap;
        return ticks;
    }
    if (presentation.gl_top) {'''),
        ('''#endif
        {
            native_top=nds_gpu2d_framebuffer(0);''',
         '''#endif
        if (!presentation.deko) {
            native_top=nds_gpu2d_framebuffer(0);'''),
        ('        // Digest the exact surfaces the presenter was handed,',
         '''        if (presentation.deko && (frame_digest_enabled() || g_black_band.enabled)) {
            top_pixels = nds_gpu2d_framebuffer(0);
            bottom_pixels = nds_gpu2d_framebuffer(1);
            observe_top_black_bands(top_pixels, shown_frames);
        }
        // Digest the exact surfaces the presenter was handed,'''),
    ])

    stage(runner / 'src/runtime_menu_apply.inc', [
        ('''    if (!(flags & kRuntimeApplyLayout))
        return KmaRuntimeApplyResult::None;''', '''    if (!(flags & kRuntimeApplyLayout))
        return KmaRuntimeApplyResult::None;

    if (presentation.deko) {
        presentation.side_by_side = options.screen_layout != NdsScreenLayout::Stacked;
        return KmaRuntimeApplyResult::Rebuilt;
    }'''),
        ('    if (!create_presentation(options, fresh)) {',
         '    if (!create_presentation(options, fresh, false)) {'),
    ])

    stage(runner / 'src/switch_main.cpp', [
        ('    if (access("cpu-profile", F_OK) == 0) {',
         '''    setenv("KMA_DEKO_RENDERER", "1", 1);
    if (access("deko-validate", F_OK) == 0) setenv("KMA_DEKO_VALIDATE", "1", 1);
    if (access("deko-no-tiles", F_OK) == 0) setenv("KMA_DEKO_NO_TILES", "1", 1);
    if (access("cpu-profile", F_OK) == 0) {'''),
    ])

