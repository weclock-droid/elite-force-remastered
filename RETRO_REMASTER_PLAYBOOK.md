# Retro Game Remastering Playbook

Practical principles, pipeline patterns, and hard-won pitfalls learned while remastering **Star Trek: Voyager – Elite Force + Expansion Pack** (`AwayTeamEF` Vulkan engine). Designed to be reused directly for *Elite Force II* and other classic PC games.

---

## 1. Core Architecture & Non-Destructive Layering

Never modify original retail game files or user saves while iterating. Keep every enhancement isolated, reversible, and deterministically ordered.

- **Keep retail installs immutable.** Copy or reference base assets from the GOG install (`G:\games\...`) read-only; build the remaster in a dedicated workspace directory.
- **Isolate automated testing.** Always pass a separate `fs_homepath` (e.g., `weaptest_home/`) for test runs and screenshots so automated configs never overwrite personal keybinds, graphics settings, or saves.
- **Use numbered archive layers, never repeated letter prefixes.**
  > [!WARNING]
  > In Quake 3 / id Tech 3 engines, `Q_stricmp` compares filenames using `toupper()`, where `'_'` (ASCII 95) sorts **after** `'Z'` (ASCII 90). That means `zzz_base.pk3` silently **overrides** `zzzz_patch.pk3` and `zzzzz_final.pk3`!

  Always use fixed-width numbered prefixes (`z10_`, `z20_`, …, `z70_`) so priority is unambiguous:
  ```text
  z10_custom_hd.pk3               # Broad AI-upscaled world/architecture base
  z20_ef2_audio.pk3               # Upgraded SFX & footsteps
  z21_ef2_weapons.pk3             # Converted sequel weapon models & shaders
  z22_gore_fx.pk3                 # Combat decals & FX
  z30_hd_faces.pk3                # Gentler face/head texture pass
  z40_hd_hud_fonts.pk3            # Vector-rendered fonts, HUD digits & icons
  z41_ef2_hud.pk3                 # Updated weapon selection icons
  z50_voyager_media.pk3           # Theme music & HD levelshots
  z60_hd_voyager_lcars.pk3        # Hand-reworked architecture, consoles & LCARS
  z70_custom_lcars_portraits.pk3  # Highest-priority bespoke fixes (MSDs, portraits, shaders)
  ```
- **Preserve struct sizes in game DLLs.** Avoid changing the layout or size of core gameplay structs (`gNPC_t`, `gentity_t`, `playerState_t`, `cg_t`, `centity_t`) so existing savegames, scripts, and co-op compatibility stay intact.
- **Ship a single-click launcher.** Wrap engine flags, DLL `PATH` additions, and renderer cvars inside a `.bat` → `.vbs` (hidden console) → Desktop `.lnk` chain.

---

## 2. Engine & Modern Shader Pipeline

Start from a modern 64-bit source port with Vulkan/SDL2 rather than trying to decompile retail binaries from scratch.

- **Modernize lighting in the fragment shader without rebuilding levels:**
  - **Screen-space derivative micro-bump normal mapping** (Schüler surface gradient from diffuse luminance) adds crisp surface relief to flat retro geometry.
  - **PBR-inspired GGX specular + Schlick Fresnel** with quadratic windowed light falloff gives metals, consoles, and wet grates realistic highlights.
  - **Post-processing stack:** ACES Filmic tonemapping + soft-knee HDR bloom + light 5-tap Contrast Adaptive Sharpening (CAS, e.g. `-0.25`) + subtle vignette + ordered Bayer dithering to prevent dark-gradient banding.
  - **Defaults that pay off immediately:** 4× MSAA, 16× anisotropic filtering, trilinear mipmapping, and clamped valid cvar ranges (watch console warnings — out-of-range cvars like `r_dlightIntensity 1.15` when max is `1.0` can silently clamp or warn).
- **The Shadow Rule:** *Never globally lift shadows in tonemapping just to make one object visible.* Lifting black levels destroys moody areas (like Borg cubes). Instead, fix the specific asset's material or add a dedicated subtle self-lit shader (e.g., brushed silver-steel ladders with a low constant sheen).

---

## 3. Asset Modernization: The "Right Tool per Asset" Matrix

AI upscaling is **not** one-size-fits-all. Different asset classes degrade badly when fed through the same model.

| Asset Category | Best Approach | Why / Pitfall Avoided |
| :--- | :--- | :--- |
| **World / Architecture / Tech** | 4× AI upscale (sci-fi/real-world model) | Adds crisp panel lines and grime efficiently. Queue GPU jobs behind active workloads and add a cooldown buffer. |
| **Character Faces & Heads** | Gentler 2× transformer model (`DAT_x2`) blended ~65/35 with Lanczos 2× | Aggressive 4× GAN models hallucinate uncanny eyes, teeth, and skin artifacts on low-poly retro faces. |
| **Real Portraits / Icons** | Source high-res actor/reference photos cropped cleanly (`256×256`) | Far sharper and more faithful than upscaling blurry `64×64` originals. |
| **UI, LCARS Panels & Displays** | Hand-reworked art, real high-res schematics (e.g., MSDs), or vector redraws | AI upscalers turn crisp straight lines and tiny panel labels into mushy blobs. |
| **Bitmap Fonts & HUD Numbers** | **Re-render directly from TrueType (`.ttf`) vectors** | Produces razor-sharp typography at any resolution, matching the exact aesthetic (e.g., `AGENCYB.TTF` for Starfleet/LCARS). |
| **Detail / Glare Overlays** | Tone down (`0.2×–0.3×`) baked `gleam*` textures | Old specular/glare overlays look washed out and overly shiny once combined with ACES + PBR specular. |
| **Recessed Interactive Props** | Custom material texture + subtle self-lit shader | Keeps dark areas atmospheric while keeping critical paths (like ladders) clearly readable. |

### Critical Bitmap Font & TGA Pitfalls
1. **Always check the engine's exact UV mapping table first** (e.g., `ext_data/fonts.dat` + `special*PropChars` height offsets in `ui_atoms.cpp`).
2. **Check horizontal alignment inside fixed-grid sheets.** Some engines (like EF1's `charsgrid_med.tga`) store glyphs **left-aligned** inside the left half of each cell rather than centered. Centering them causes the engine to slice off half of every letter!
3. **Measure the original's *visible* non-black RGB+alpha bounding box, not just the alpha box or full canvas.** In EF1, large HUD digits (`16×32`) keep built-in horizontal/vertical padding (`norm x ≈ 0.21–0.79`, `y ≈ 0.125–0.906`). Filling the full quad makes adjacent numbers overlap in-game.
4. **Deduplicate shared glyph boxes.** If lowercase `a–z` share the exact `(x, y)` coordinates with uppercase `A–Z` (as in `chars_tiny` and `chars_big`), write each box once keeping the primary uppercase codepoint.
5. **Force TGA byte 17 alpha descriptor to `0x08`.** Pillow sometimes writes `0x00` in the low nibble of byte 17 (`ImageDescriptor`) when saving uncompressed RGBA TGAs, causing some engines to drop the alpha channel and render solid white boxes:
   ```python
   raw = bytearray(buf.getvalue())
   raw[17] = (raw[17] & 0xF0) | 0x08
   ```

---

## 4. Backporting Assets from Sequels (Models & Audio)

Sequel assets (e.g., *EF2* weapons and SFX backported into *EF1*) can massively elevate feel, but coordinate and shader conventions rarely match 1:1.

- **1st-person viewmodel alignment:** Account for the hand-tag coordinate frame by applying inverse hand-tag counter-rotation (`H^T @ R_aim`) so weapons aren't tilted sideways.
- **3rd-person world models:** Match the target game's `_w.md3` orientation directly so beams/projectiles fire from the barrel rather than the character's chest.
- **Near-plane clearance:** Retro engines often use `r_znear 4.0`. Ensure viewmodel vertices stay past `min_cam_x >= r_znear + margin` (e.g., `4.6`) while shifting framing and `tag_flash` together so weapons never turn invisible/clipped close to the camera.
- **Opaque base stages + `cull none`:** Sequel shaders often pack specular masks into the diffuse alpha channel. Exporting them naively as `GL_SRC_ALPHA` turns the weapon see-through! Force opaque RGB base stages and add `cull none` on thin weapon geometry.

---

## 5. Modern FPS Gameplay, Controls & AI Polish

Visuals get players to launch a remaster; controls, feedback, and pacing keep them playing.

- **Modern input defaults** (back up original config first): WASD, `Space` jump, `Ctrl`/`C` crouch, `Shift` walk (`cl_run 1`), `E`/`F` interact, scroll/`1–9` weapons, `F5`/`F9` quicksave/quickload, raw mouse (`m_filter 0`), wider modern FOV (`cg_fov 90`).
- **Tactile weapon feel:** Frame-rate-independent angular-velocity weapon sway (`dYaw/dt`, `dPitch/dt`), positional lag, subtle strafe roll (`±1.1°`), figure-8 breathing sway, and spring-damped recoil.
- **Clear modern combat feedback:** Hit-markers + kill-confirm audio/brackets, directional damage arcs around the crosshair, subtle enemy target health bar, low-HP vignette pulse, and shield-hit shimmer — all gated behind toggleable cvars (`cg_modernWeapons`, `cg_gore`, `g_smartAI`).
- **Smart, fair AI:** Add cover-seeking and smarter tactical reactions without inflating bullet-sponge HP or laser accuracy.

---

## 6. Verification & QA Checklist

Retro engines fail silently in ways that offscreen contact sheets never catch.

- **Always bypass launcher UI in automated runs.** Pass the engine's direct-launch flag (e.g., `+set com_holomatch 0` via `run-efsp.bat`) so tests don't stall on a GUI launcher dialog.
- **Use the right single-player map command.** In `AwayTeamEF`, `efsp <map>` loads native SP `efgame.dll`, whereas `devmap`/`spdevmap` can accidentally load multiplayer `qagame.qvm`.
- **Test weapons against bright backgrounds AND while moving.** Black backgrounds hide transparency bugs and near-plane clipping; moving exposes sway, lag, and muzzle-flash drift.
- **Run an automated full-campaign level sweep.** Script loading every SP map in sequence and check logs for crashes, missing shaders, or asset errors (`0` crashes across all 66 maps in EF1).
- **Verify fonts & UI *live in-engine*, not just on a contact sheet.** A contact sheet can look razor-sharp while hiding a cell-alignment slice (`charsgrid_med.tga`) or tight HUD spacing overlap (`zero`–`nine.tga`). Always check a menu screen, a console/notification line, **and** live gameplay HUD numbers.

---

## 7. Quick-Start Blueprint for the Next Game (e.g., *Elite Force II*)

1. **Audit & isolate:** Identify the best modern 64-bit source port, keep retail installs read-only, create a workspace and isolated test `fs_homepath`.
2. **Establish numbered layers:** Set up `z10_`–`z70_` archive naming and confirm the engine's exact load-order comparator on day one.
3. **Modernize the renderer:** Tune lighting shaders, tonemapping, AA/AF, and bloom first so every subsequent asset is judged under the final lighting.
4. **Upgrade assets by class:** Queue 4× AI upscaling for world textures, gentler 2× blended pass for faces, TrueType vector rebuilds for fonts/HUD, and hand-reworked art for UI/displays.
5. **Polish feel & controls:** Back up stock configs, apply modern shooter controls, weapon sway, hit feedback, and AI tweaks behind cvars.
6. **Verify live & ship:** Run the full-level audit, bright-background weapon sweep, and live menu + HUD + console screenshot checks, then wrap it in a single-click desktop shortcut.
