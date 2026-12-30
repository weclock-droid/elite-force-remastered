import os
#!/usr/bin/env python3
"""Recover true 4th-byte alpha channels from 32-bit TGAs whose header byte 17
has attr=0x00 (causing Pillow to ignore alpha and treat them as opaque).

Matches Quake 3 / AwayTeamEF's tr_image_tga.c row order and RLE decoding.
Updates hd_pack/upscaled/*.tga in place using already-upscaled RGB + Lanczos-upscaled alpha.
"""
from __future__ import annotations

import pathlib
import struct
import sys

from PIL import Image

HD_ROOT = pathlib.Path(os.environ.get("EF1_HD_ROOT", str(pathlib.Path(__file__).resolve().parent.parent / "hd_pack")))
RAW_DIR = HD_ROOT / "raw"
UPSCALED_DIR = HD_ROOT / "upscaled"


def extract_tga32_alpha(tga_bytes: bytes) -> Image.Image | None:
    if len(tga_bytes) < 18:
        return None
    id_len, cmap_type, img_type, _, _, _, _, _, w, h, bpp, attr = struct.unpack_from("<BBBHHBHHHHBB", tga_bytes, 0)
    if bpp != 32 or w <= 0 or h <= 0 or cmap_type != 0:
        return None
    pos = 18 + id_len
    total = w * h
    alphas = bytearray(total)

    if img_type == 2:
        if pos + total * 4 > len(tga_bytes):
            return None
        alphas[:] = tga_bytes[pos + 3 : pos + total * 4 : 4]
    elif img_type == 10:
        out_i = 0
        while out_i < total and pos < len(tga_bytes):
            packet = tga_bytes[pos]
            pos += 1
            count = (packet & 0x7F) + 1
            if packet & 0x80:
                if pos + 4 > len(tga_bytes):
                    return None
                a = tga_bytes[pos + 3]
                pos += 4
                end_i = min(total, out_i + count)
                for k in range(out_i, end_i):
                    alphas[k] = a
                out_i = end_i
            else:
                if pos + count * 4 > len(tga_bytes):
                    return None
                end_i = min(total, out_i + count)
                for k in range(out_i, end_i):
                    alphas[k] = tga_bytes[pos + 3]
                    pos += 4
                out_i = end_i
        if out_i != total:
            return None
    else:
        return None

    alpha_im = Image.frombytes("L", (w, h), bytes(alphas))
    if (attr & 0x20) == 0:
        # Standard TGA is bottom-to-top; Pillow images are top-to-bottom
        alpha_im = alpha_im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return alpha_im


def main() -> int:
    raw_tgas = sorted(RAW_DIR.rglob("*.tga"))
    scanned = 0
    with_real_alpha = 0
    fixed = 0
    already_ok = 0
    errors: list[str] = []

    for raw_path in raw_tgas:
        scanned += 1
        rel = raw_path.relative_to(RAW_DIR)
        try:
            alpha_im = extract_tga32_alpha(raw_path.read_bytes())
            if alpha_im is None:
                continue
            mn, mx = alpha_im.getextrema()
            if mn >= 255:
                continue
            with_real_alpha += 1

            up_path = UPSCALED_DIR / rel
            if not up_path.is_file():
                continue

            with Image.open(up_path) as up_im:
                up_im.load()
                if up_im.mode == "RGBA":
                    u_mn, _ = up_im.getchannel("A").getextrema()
                    if u_mn < 255:
                        already_ok += 1
                        continue
                rgb = up_im.convert("RGB")
                up_a = alpha_im.resize(rgb.size, Image.Resampling.LANCZOS)
                rgba = rgb.convert("RGBA")
                rgba.putalpha(up_a)
            rgba.save(up_path, format="TGA", compression="tga_rle")
            fixed += 1
            if any(k in rel.as_posix().lower() for k in ("ybeam", "gbeam", "beam.tga")):
                print(f"  FIXED {rel.as_posix()} -> {rgb.size} RGBA alpha=({mn}..{mx})")
        except Exception as exc:
            errors.append(f"{rel.as_posix()}: {exc}")

    print(f"\nScanned {scanned} raw TGAs: {with_real_alpha} have real alpha (<255)")
    print(f"  already_ok={already_ok}, fixed={fixed}, errors={len(errors)}")
    if errors:
        for e in errors[:15]:
            print("  ERR:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
