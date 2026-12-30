import io
import os
import re
import zipfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

BASE_EF = Path(os.environ.get("EF1_BASE", str(Path(__file__).resolve().parent.parent / "BaseEF")))
PAK0 = BASE_EF / "pak0.pk3"
Z40 = BASE_EF / "z40_hd_hud_fonts.pk3"
UI_ATOMS = Path(os.environ.get("EF1_AWAYTEAMEF", str(Path(__file__).resolve().parent.parent / "AwayTeamEF"))) / "efgame" / "src" / "ui" / "ui_atoms.cpp"
SCRATCH = Path(os.environ.get("EF_FONT_DIR", r"C:\Windows\Fonts"))
OUT_PREVIEW = SCRATCH / "fonts_vector_preview.jpg"

FONT_MAIN_PATH = str(SCRATCH / "AGENCYB.TTF")
FONT_FALLBACK_PATH = str(SCRATCH / "arialbd.ttf")


def save_tga_rgba_bytes(img: Image.Image) -> bytes:
    """Save RGBA Image as uncompressed TGA with explicit 8-bit alpha descriptor (0x08)."""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    buf = io.BytesIO()
    img.save(buf, format="TGA", compression=None)
    raw = bytearray(buf.getvalue())
    # Force low nibble of ImageDescriptor (byte 17) to 8 (8-bit alpha channel)
    raw[17] = (raw[17] & 0xF0) | 0x08
    return bytes(raw)


def parse_fonts_dat(dat_text: str):
    clean = re.sub(r"//.*", "", dat_text)
    tables = []
    depth = 0
    cur = None
    entry = None
    for m in re.finditer(r"\{|\}|-?\d+", clean):
        tok = m.group(0)
        if tok == "{":
            depth += 1
            if depth == 1:
                cur = []
            elif depth == 2:
                entry = []
        elif tok == "}":
            if depth == 2:
                cur.append(tuple(entry))
            elif depth == 1:
                tables.append(cur)
            depth -= 1
        else:
            if depth == 2:
                entry.append(int(tok))
    return tables  # [propMapTiny, propMap, propMapBig]


def parse_special_tables(src_text: str):
    res = {}
    for name in ("specialTinyPropChars", "specialPropChars", "specialBigPropChars"):
        m = re.search(rf"static int {name}\[CHARMAX\]\[2\]\s*=\s*\{{(.*?)\}};", src_text, re.S)
        if not m:
            raise RuntimeError(f"Could not find {name} in ui_atoms.cpp")
        pairs = re.findall(r"\{\s*(-?\d+)\s*,\s*(-?\d+)\s*\}", m.group(1))
        res[name] = [(int(a), int(b)) for a, b in pairs[:256]]
    return res


def codepoint_to_char(cp: int) -> str:
    b = bytes([cp])
    try:
        return b.decode("cp1252")
    except UnicodeDecodeError:
        return b.decode("latin1")


def find_font_size_for_cap_height(font_path: str, target_cap_h: float) -> ImageFont.FreeTypeFont:
    best_font = ImageFont.truetype(font_path, int(target_cap_h))
    best_diff = 1e9
    for sz in range(max(8, int(target_cap_h * 0.8)), int(target_cap_h * 2.2) + 4):
        f = ImageFont.truetype(font_path, sz)
        bbox = f.getbbox("H", anchor="ls")
        h = bbox[3] - bbox[1]
        diff = abs(h - target_cap_h)
        if diff < best_diff:
            best_diff = diff
            best_font = f
    return best_font


def render_glyph_alpha(ch: str, font_main: ImageFont.FreeTypeFont, font_fb: ImageFont.FreeTypeFont,
                       target_cap_h: float, baseline_ref_size: int):
    """Render glyph onto a generous temp canvas with anchor='ls' at baseline y=pad.
    Returns (alpha_img, bbox_in_temp, used_y_baseline) or (None, None, None) if empty.
    """
    canvas_w = int(target_cap_h * 4) + 64
    canvas_h = int(target_cap_h * 4) + 64
    bx = canvas_w // 2
    by = int(canvas_h * 0.65)

    for font in (font_main, font_fb):
        tmp = Image.new("L", (canvas_w, canvas_h), 0)
        d = ImageDraw.Draw(tmp)
        try:
            # Check if character actually has a glyph in font
            d.text((bx, by), ch, font=font, fill=255, anchor="ls")
        except Exception:
            continue
        bb = tmp.getbbox()
        if bb is not None and (bb[2] > bb[0]) and (bb[3] > bb[1]):
            return tmp, bb, bx, by
    return None, None, None, None


def render_proportional_atlas(name: str, table, specials, base_h: int, scale: int,
                              cap_ratio: float, cap_y_offset_ratio: float,
                              font_main_size_scale: float = 1.0):
    size = 256 * scale
    atlas = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    alpha_canvas = Image.new("L", (size, size), 0)

    box_base_h = base_h * scale
    target_cap_h = box_base_h * cap_ratio * font_main_size_scale

    font_main = find_font_size_for_cap_height(FONT_MAIN_PATH, target_cap_h)
    font_fb = find_font_size_for_cap_height(FONT_FALLBACK_PATH, target_cap_h)

    # Measure H cap height for consistent baseline positioning
    h_bbox = font_main.getbbox("H", anchor="ls")
    h_top = h_bbox[1]  # negative offset above baseline
    h_height = h_bbox[3] - h_bbox[1]

    # Baseline inside a standard box of height box_base_h (relative to box top)
    # Center the cap height vertically with slight top bias for descenders
    std_baseline_in_box = int(round((box_base_h - h_height) * cap_y_offset_ratio - h_top))

    # Deduplicate by (x, y) keeping first (uppercase) codepoint
    seen_xy = set()
    placed = 0
    clamped = 0
    skipped = 0

    for cp, (gx, gy, gw) in enumerate(table):
        if cp <= 32 or gw <= 0:
            continue
        if (gx, gy) in seen_xy:
            continue
        seen_xy.add((gx, gy))

        ch = codepoint_to_char(cp)
        spec_h_add, spec_y_off = specials[cp]
        box_h = (base_h + spec_h_add) * scale
        box_w = gw * scale
        x0 = gx * scale
        y0 = gy * scale

        # Clamp box strictly to atlas bounds
        max_w = min(box_w, size - x0)
        max_h = min(box_h, size - y0)
        if max_w <= 0 or max_h <= 0:
            skipped += 1
            continue

        tmp, bb, bx, by = render_glyph_alpha(ch, font_main, font_fb, target_cap_h, font_main.size)
        if tmp is None:
            skipped += 1
            continue

        gw_px = bb[2] - bb[0]
        gh_px = bb[3] - bb[1]
        crop = tmp.crop(bb)

        # Position relative to shared baseline (adjusted by spec_y_off * scale)
        # Note: in engine, ay = holdY + spec_y_off * scaley, so the baseline inside the
        # texture shifts by -spec_y_off * scale relative to box top.
        baseline_in_box = std_baseline_in_box - spec_y_off * scale
        rel_top = baseline_in_box + (bb[1] - by)

        pad_x = 1 if scale >= 4 else 0
        pad_y = 1 if scale >= 4 else 0
        avail_w = max(1, max_w - pad_x * 2)
        avail_h = max(1, max_h - pad_y * 2)

        # Gently scale down horizontally if wider than box, keeping vertical intact unless needed
        new_w = gw_px
        new_h = gh_px
        did_clamp = False
        if new_w > avail_w:
            new_w = avail_w
            did_clamp = True
        if new_h > avail_h:
            new_h = avail_h
            did_clamp = True

        if did_clamp:
            crop = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)
            clamped += 1

        # Horizontal center inside box
        dest_x = x0 + (max_w - new_w) // 2
        # Vertical: keep baseline alignment, only shift if overflowing top/bottom
        dest_y = y0 + rel_top
        if new_h != gh_px:
            # If height was compressed, fit cleanly within vertical padding
            dest_y = y0 + (max_h - new_h) // 2
        else:
            if dest_y < y0 + pad_y:
                dest_y = y0 + pad_y
            if dest_y + new_h > y0 + max_h - pad_y:
                dest_y = y0 + max_h - pad_y - new_h

        # Strict clip guard to guarantee zero bleed into neighbor boxes
        dest_x = max(x0, min(dest_x, x0 + max_w - new_w))
        dest_y = max(y0, min(dest_y, y0 + max_h - new_h))

        # Paste using max so overlapping transparent margins never erase anything
        existing = alpha_canvas.crop((dest_x, dest_y, dest_x + new_w, dest_y + new_h))
        merged = Image.eval(crop, lambda v: v)
        # Composite with max via alpha_composite on L or ImageChops.lighter
        from PIL import ImageChops
        alpha_canvas.paste(ImageChops.lighter(existing, merged), (dest_x, dest_y))
        placed += 1

    atlas.putalpha(alpha_canvas)
    print(f"[{name}] {size}x{size} (S={scale}): font={font_main.size}px, placed={placed}, clamped={clamped}, skipped={skipped}")
    return atlas


def render_charsgrid_med(pak0_zip: zipfile.ZipFile) -> Image.Image:
    size = 1024
    cell = size // 16  # 64 px
    alpha_canvas = Image.new("L", (size, size), 0)

    # Preserve control/cursor/UI symbols in cells 0..31 from pak0
    orig = Image.open(io.BytesIO(pak0_zip.read("gfx/2d/charsgrid_med.tga"))).convert("RGBA")
    orig_cell = orig.width // 16  # 16 px
    orig_alpha = orig.split()[3]
    for cp in range(32):
        col = cp % 16
        row = cp // 16
        c_img = orig_alpha.crop((col * orig_cell, row * orig_cell, (col + 1) * orig_cell, (row + 1) * orig_cell))
        if c_img.getbbox() is not None:
            up = c_img.resize((cell, cell), Image.Resampling.NEAREST)
            alpha_canvas.paste(up, (col * cell, row * cell))

    # Render printable ASCII 33..126 and Latin-1 160..255 with AGENCYB.TTF
    # EF1's charsgrid_med.tga is LEFT-ALIGNED inside the left half of each 16x16 cell
    # (pak0 glyphs sit at x=1..8 out of 16, y=1..15 out of 16).
    target_cap_h = 50.0
    font_main = find_font_size_for_cap_height(FONT_MAIN_PATH, target_cap_h)
    font_fb = find_font_size_for_cap_height(FONT_FALLBACK_PATH, target_cap_h)
    h_bbox = font_main.getbbox("H", anchor="ls")
    h_top = h_bbox[1]
    h_height = h_bbox[3] - h_bbox[1]
    std_baseline = int(round(4 - h_top))

    pad_x = 4
    pad_y = 2
    avail_w = 26  # Left half of 64px cell (x=4..30), matching pak0 x=1..8 of 16
    avail_h = cell - pad_y * 2
    placed = 0
    clamped = 0

    for cp in list(range(33, 127)) + list(range(160, 256)):
        ch = codepoint_to_char(cp)
        col = cp % 16
        row = cp // 16
        x0 = col * cell
        y0 = row * cell

        tmp, bb, bx, by = render_glyph_alpha(ch, font_main, font_fb, target_cap_h, font_main.size)
        if tmp is None:
            continue
        gw_px = bb[2] - bb[0]
        gh_px = bb[3] - bb[1]
        crop = tmp.crop(bb)

        new_w, new_h = gw_px, gh_px
        if new_w > avail_w:
            new_w = avail_w
            clamped += 1
        if new_h > avail_h:
            new_h = avail_h
            clamped += 1
        if (new_w, new_h) != (gw_px, gh_px):
            crop = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)

        # Left-align inside the cell's left half (matching pak0)
        dest_x = x0 + pad_x
        if new_h != gh_px:
            dest_y = y0 + (cell - new_h) // 2
        else:
            dest_y = y0 + std_baseline + (bb[1] - by)
            dest_y = max(y0 + pad_y, min(dest_y, y0 + cell - pad_y - new_h))

        alpha_canvas.paste(crop, (dest_x, dest_y))
        placed += 1

    atlas = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    atlas.putalpha(alpha_canvas)
    print(f"[charsgrid_med] {size}x{size}: font={font_main.size}px, placed={placed}, clamped={clamped}")
    return atlas


def render_large_digit(ch: str, w: int = 128, h: int = 256) -> Image.Image:
    alpha = Image.new("L", (w, h), 0)
    # Match pak0.pk3's exact visible digit footprint inside 16x32 (norm x=0.21..0.79, y=0.125..0.906)
    # -> 74x200 px at y=32..232 inside 128x256 so adjacent HUD digits never overlap or clip LCARS bars.
    target_h = int(round(h * 0.781))  # 200 px
    font = find_font_size_for_cap_height(FONT_MAIN_PATH, target_h)
    tmp = Image.new("L", (w * 3, h * 2), 0)
    d = ImageDraw.Draw(tmp)
    d.text((w, int(h * 1.4)), ch, font=font, fill=255, anchor="ls")
    bb = tmp.getbbox()
    crop = tmp.crop(bb)
    avail_w = 74   # x=27..101 (norm 0.21..0.79)
    avail_h = 200  # y=32..232 (norm 0.125..0.906)
    cw, ch_px = crop.size
    scale_y = avail_h / ch_px
    new_h = avail_h
    new_w = int(round(cw * scale_y))
    if new_w > avail_w:
        new_w = avail_w
    resized = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)
    alpha.paste(resized, ((w - new_w) // 2, 32))
    out = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    out.putalpha(alpha)
    return out


def render_minus(size: int = 128, thickness_ratio: float = 0.16, width_ratio: float = 0.68) -> Image.Image:
    alpha = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(alpha)
    bw = int(size * width_ratio)
    bh = int(size * thickness_ratio)
    x0 = (size - bw) // 2
    y0 = (size - bh) // 2
    d.rectangle((x0, y0, x0 + bw, y0 + bh), fill=255)
    out = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    out.putalpha(alpha)
    return out


def make_preview(chars_tiny, chars_medium, chars_big, charsgrid_med, digits_map):
    W, H = 1600, 1200
    bg = Image.new("RGB", (W, H), (18, 20, 26))
    d = ImageDraw.Draw(bg)
    lbl_font = ImageFont.truetype(FONT_MAIN_PATH, 26)

    def place_crop(img: Image.Image, src_box, dst_pos, dst_size, label: str, tint=(255, 220, 140)):
        c = img.crop(src_box).resize(dst_size, Image.Resampling.LANCZOS)
        # Render on dark card with subtle border
        x, y = dst_pos
        card = Image.new("RGBA", dst_size, (10, 12, 16, 255))
        card.alpha_composite(c)
        bg.paste(card.convert("RGB"), (x, y))
        d.rectangle((x - 1, y - 1, x + dst_size[0], y + dst_size[1]), outline=(70, 80, 100))
        d.text((x, y - 30), label, font=lbl_font, fill=tint)

    # Top row: chars_tiny (top portion) and chars_big (top portion)
    place_crop(chars_tiny, (0, 0, 2048, 700), (24, 48), (760, 260), "chars_tiny.tga (2048x2048, S=8) - top rows")
    place_crop(chars_big, (0, 0, 1024, 512), (812, 48), (760, 260), "chars_big.tga (1024x1024, S=4) - top rows")

    # Middle row: chars_medium (top half) and charsgrid_med (ASCII rows 2..7)
    place_crop(chars_medium, (0, 0, 1024, 512), (24, 360), (760, 380), "chars_medium.tga (1024x1024, S=4) - mixed case")
    place_crop(charsgrid_med, (0, 128, 1024, 512), (812, 360), (760, 380), "charsgrid_med.tga (1024x1024) - console ASCII")

    # Bottom row: chars_tiny high-ASCII check + Large HUD digits 0-9 & minus
    place_crop(chars_tiny, (0, 700, 2048, 1300), (24, 800), (760, 220), "chars_tiny.tga - symbols / accented")

    d.text((812, 770), "Large HUD Digits (128x256) + Minus (128x128)", font=lbl_font, fill=(255, 160, 80))
    dx = 812
    for key in ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "minus"]:
        im = digits_map[key]
        dw, dh = (64, 128) if key != "minus" else (64, 64)
        dy = 820 if key != "minus" else 852
        tinted = Image.new("RGBA", im.size, (255, 150, 50, 255))
        tinted.putalpha(im.split()[3])
        card = Image.new("RGBA", (dw, dh), (10, 12, 16, 255))
        card.alpha_composite(tinted.resize((dw, dh), Image.Resampling.LANCZOS))
        bg.paste(card.convert("RGB"), (dx, dy))
        dx += dw + 4

    # Sample word strip showing real baseline feel from charsgrid_med
    d.text((24, 1060), "Generated with AGENCYB.TTF + arialbd.ttf fallback | TGA alpha descriptor = 0x08 | Zero neighbor bleed guard",
           font=lbl_font, fill=(160, 190, 220))
    bg.save(OUT_PREVIEW, quality=92)
    print(f"Saved preview: {OUT_PREVIEW}")


def main():
    with zipfile.ZipFile(PAK0, "r") as zpak:
        fonts_dat = zpak.read("ext_data/fonts.dat").decode("latin1")
        tables = parse_fonts_dat(fonts_dat)
        specials = parse_special_tables(UI_ATOMS.read_text(encoding="latin1"))

        chars_tiny = render_proportional_atlas(
            "chars_tiny", tables[0], specials["specialTinyPropChars"],
            base_h=10, scale=8, cap_ratio=0.78, cap_y_offset_ratio=0.45
        )
        chars_medium = render_proportional_atlas(
            "chars_medium", tables[1], specials["specialPropChars"],
            base_h=16, scale=4, cap_ratio=0.76, cap_y_offset_ratio=0.42
        )
        chars_big = render_proportional_atlas(
            "chars_big", tables[2], specials["specialBigPropChars"],
            base_h=24, scale=4, cap_ratio=0.80, cap_y_offset_ratio=0.44
        )
        charsgrid_med = render_charsgrid_med(zpak)

    digit_names = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    digits_map = {}
    for idx, nm in enumerate(digit_names):
        digits_map[nm] = render_large_digit(str(idx), 128, 256)
    digits_map["minus"] = render_minus(128, 0.16, 0.68)
    digits_map["t_minus"] = render_minus(128, 0.18, 0.72)

    make_preview(chars_tiny, chars_medium, chars_big, charsgrid_med, digits_map)

    replacements = {
        "gfx/2d/chars_tiny.tga": save_tga_rgba_bytes(chars_tiny),
        "gfx/2d/chars_medium.tga": save_tga_rgba_bytes(chars_medium),
        "gfx/2d/chars_big.tga": save_tga_rgba_bytes(chars_big),
        "gfx/2d/charsgrid_med.tga": save_tga_rgba_bytes(charsgrid_med),
    }
    for nm, img in digits_map.items():
        replacements[f"gfx/2d/numbers/{nm}.tga"] = save_tga_rgba_bytes(img)

    # Atomic rebuild of z40_hd_hud_fonts.pk3 preserving all other entries
    tmp_z40 = Z40.with_suffix(".pk3.tmp")
    kept = 0
    replaced = 0
    added = 0
    with zipfile.ZipFile(Z40, "r") as zin, zipfile.ZipFile(tmp_z40, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        written = set()
        for info in zin.infolist():
            norm = info.filename.replace("\\", "/")
            if norm in replacements:
                zout.writestr(norm, replacements[norm])
                written.add(norm)
                replaced += 1
            else:
                zout.writestr(info, zin.read(info.filename))
                kept += 1
        for k, data in sorted(replacements.items()):
            if k not in written:
                zout.writestr(k, data)
                added += 1

    os.replace(tmp_z40, Z40)
    print(f"Updated {Z40.name}: kept={kept}, replaced={replaced}, added={added}, size={Z40.stat().st_size / (1024*1024):.2f} MB")


if __name__ == "__main__":
    main()
