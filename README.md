# Star Trek: Voyager – Elite Force (Remastered)

> **Modern Vulkan PBR shaders, crisp TrueType vector LCARS fonts & HUD numbers, Elite Force II weapon/audio backport toolkit, smarter cover-seeking AI, and modern FPS controls for the single-player campaign + Expansion Pack.**

[![GitHub Pages Showcase](https://img.shields.io/badge/LCARS_Showcase-GitHub_Pages-FF9900?style=for-the-badge)](https://weclock-droid.github.io/elite-force-remastered/)
[![Engine Fork](https://img.shields.io/badge/AwayTeamEF-remaster--vulkan--modern-CC99CC?style=for-the-badge)](https://github.com/weclock-droid/AwayTeamEF/tree/remaster-vulkan-modern)
[![License: GPL v2](https://img.shields.io/badge/License-GPL_v2-9999FF?style=for-the-badge)](LICENSE)

> **Bring Your Own Retail Copy:** This repository contains **zero** copyrighted retail game files, textures, sounds, models, or media. To build and play the remaster, you must supply your own legal copy of **Star Trek: Voyager – Elite Force** (GOG or CD). A copy of **Star Trek: Elite Force II** is optional if you want to run the weapon & audio backport scripts.

---

## Before & After Preview (Vanilla 2000 vs. Remastered)

![Elite Force Vanilla 2000 vs Remastered Showcase](docs/assets/comparison_showcase.jpg)

| USS Voyager Bridge | Borg Cube Corridor |
| :---: | :---: |
| ![Voyager Bridge Split](docs/assets/split_voy1.jpg) | ![Borg Cube Split](docs/assets/split_borg2.jpg) |
| **Borg Beam-In & Weapons** | **LCARS Interface & Vector Fonts** |
| ![Borg Beam-In Split](docs/assets/split_borg3.jpg) | ![LCARS Menu Split](docs/assets/split_menu.jpg) |

---

## Highlights

- **Vulkan PBR & Post-Processing Pipeline** (`AwayTeamEF` fork)
  - Screen-space derivative micro-bump normal mapping (Schüler surface gradient)
  - GGX (Trowbridge-Reitz) specular + Schlick Fresnel + quadratic windowed falloff
  - ACES Filmic tonemapping, soft-knee HDR bloom, 5-tap CAS sharpening (`-0.25`), subtle vignette, and ordered Bayer dithering
  - 4× MSAA, 16× anisotropic filtering, trilinear mipmaps
- **Crisp Vector LCARS Typography & HUD Digits** (`tools/build_vector_fonts.py`)
  - Replaces blurry/AI-upscaled bitmap atlases (`chars_tiny.tga`, `chars_medium.tga`, `chars_big.tga`, `charsgrid_med.tga`) and HUD numbers (`zero`–`nine`, `minus`, `t_minus`) with razor-sharp TrueType vector renders
  - Matches `pak0.pk3` exact UV tables, left-aligned fixed-grid cells, visible non-black digit padding, and forced `0x08` TGA alpha descriptors
- **Elite Force II Weapon & Audio Backport Toolkit** (`tools/convert_ef2_weapons.py`, `tools/build_ef2_audio.py`)
  - Converts EF2 viewmodels/worldmodels with proper hand-tag counter-rotation (`H^T @ R_aim`), opaque RGB base stages, `cull none`, and near-plane clearance (`min_cam_x >= 4.6`)
- **Modern FPS Feel & Smart AI** (`launchers/modern-controls.cfg` + `efgame` patch)
  - WASD, `Space`/`Ctrl`/`C`/`Shift`, `E`/`F`, scroll/`1–9`, `F5`/`F9`, raw mouse (`m_filter 0`), `cg_fov 90`
  - Frame-rate-independent angular-velocity weapon sway, positional lag, strafe roll, figure-8 breathing sway, spring-damped recoil
  - Hit-markers + kill-confirm audio/brackets, directional damage arcs, target health bar, low-HP pulse, shield shimmer
  - Toggleable smart cover-seeking AI (`g_smartAI "1"`), modern weapons (`cg_modernWeapons "1"`, `g_modernWeapons "1"`), and gore (`cg_gore "1"`)
- **Verified Across All 66 Single-Player Maps** (`0` crashes, `0` load errors)

---

## Numbered `.pk3` Layer Architecture

Quake 3 / id Tech 3 engines compare filenames using `Q_stricmp` (`toupper()`), where `'_'` (ASCII 95) sorts **after** `'Z'` (ASCII 90). Always use numbered prefixes so override priority is deterministic:

| Layer | Purpose | Source |
| :--- | :--- | :--- |
| `z10_custom_hd.pk3` | 4× AI-upscaled world & architecture textures | Generated locally via `tools/hd_pipeline.py` |
| `z20_ef2_audio.pk3` | Upgraded EF2 weapon & footstep SFX | Generated locally via `tools/build_ef2_audio.py` |
| `z21_ef2_weapons.pk3` | Converted EF2 weapon models & shaders | Generated locally via `tools/convert_ef2_weapons.py` |
| `z22_gore_fx.pk3` | Enhanced combat decals & FX | Optional custom pack |
| `z30_hd_faces.pk3` | Gentler `DAT_x2` + Lanczos blended character faces | Generated locally via `tools/fix_faces.py` |
| `z40_hd_hud_fonts.pk3` | TrueType vector font sheets & HUD numbers | Generated locally via `tools/build_vector_fonts.py` |
| `z41_ef2_hud.pk3` | EF2 weapon HUD icons | Optional from EF2 |
| `z50_voyager_media.pk3` | Custom levelshots & music | User-supplied |
| `z60_hd_voyager_lcars.pk3` | Hand-reworked Voyager consoles & LCARS panels | Optional ModDB `xHD2015` |
| `z70_custom_lcars_portraits.pk3` | Highest-priority shader/visibility fixes (`shaders/z70_ladders.shader`) | Built locally |

---

## Repository Structure

```text
├── docs/index.html                 # LCARS-themed GitHub Pages showcase
├── launchers/
│   ├── run-efsp.bat                # Portable direct-launch script (bypasses launcher UI)
│   ├── launch-efsp.vbs             # Silent hidden-console Windows launcher
│   └── modern-controls.cfg         # Modern WASD / FOV / AI / weapon feel preset
├── patches/
│   ├── awayteamef-remaster.patch   # Complete source diff vs. marinohardin/AwayTeamEF
│   └── compile.py                  # Vulkan GLSL -> SPIR-V shader_data.c builder
├── shaders/
│   └── z70_ladders.shader          # Self-lit brushed-silver recessed ladder shader
├── tools/
│   ├── build_vector_fonts.py       # TrueType -> EF1 font atlas & HUD digit generator
│   ├── convert_ef2_weapons.py      # EF2 -> EF1 weapon model & shader converter
│   ├── build_ef2_audio.py          # EF2 -> EF1 weapon & footstep audio extractor
│   ├── hd_pipeline.py              # World texture extraction & upscaling pipeline
│   ├── fix_faces.py                # Gentle DAT_x2 + Lanczos face texture blender
│   └── fix_tga_alpha.py            # TGA header byte-17 (0x08) alpha fixer
├── RETRO_REMASTER_PLAYBOOK.md      # Reusable guide for remastering other retro games
└── LICENSE                         # GPLv2 notice
```

---

## How to Recreate

1. **Copy your retail EF1 assets:** Create a working folder and copy `pak0.pk3`–`pak3.pk3` from your legal *Elite Force* install into `BaseEF/` (keep the original install untouched).
2. **Build the patched engine:** Clone the [`remaster-vulkan-modern`](https://github.com/weclock-droid/AwayTeamEF/tree/remaster-vulkan-modern) branch of our `AwayTeamEF` fork (or apply `patches/awayteamef-remaster.patch`), regenerate `shader_data.c` with `patches/compile.py`, and build `efsp.exe` + `efgame.dll`.
3. **Generate vector fonts & HUD numbers:**
   ```powershell
   python tools\build_vector_fonts.py
   ```
   *(Set `EF1_BASE`, `EF1_AWAYTEAMEF`, and `EF_FONT_DIR` env vars if your paths differ.)*
4. **(Optional) Import EF2 weapons & audio** if you own *Elite Force II*:
   ```powershell
   python tools\convert_ef2_weapons.py
   python tools\build_ef2_audio.py
   ```
5. **Apply modern controls:** Copy `launchers/modern-controls.cfg` into your `baseEF` home folder and run `exec modern-controls.cfg` in-game.
6. **Launch:** Double-click `launchers/launch-efsp.vbs` (or run `launchers/run-efsp.bat`).

For the full methodology and pitfalls we hit along the way, read the **[Retro Game Remastering Playbook](RETRO_REMASTER_PLAYBOOK.md)**.

---

## Credits

- **Marino Hardin & contributors** — [`AwayTeamEF`](https://github.com/marinohardin/AwayTeamEF) (modern 64-bit Vulkan/SDL2 port)
- **`lilium-voyager`** — underlying engine foundation
- **Raven Software & id Software** — original game & GPLv2 source release
- **Star Trek** is a trademark of Paramount / CBS Studios. This is an unofficial fan remaster toolkit.
