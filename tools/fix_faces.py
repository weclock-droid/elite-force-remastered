import os
#!/usr/bin/env python3
"""Re-upscale Elite Force character face/head textures using DAT_x2.pth blended
65/35 with clean Lanczos 2x, packing them into BaseEF/zzzz_hd_faces.pk3.

Preserves original retail likenesses while removing harsh GAN outlines/artifacts.
"""
from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import spandrel
import torch
from PIL import Image

ROOT = Path(os.environ.get("EF1_ROOT", str(Path(__file__).resolve().parent.parent)))
RAW_DIR = ROOT / "hd_pack" / "raw"
MANIFEST = ROOT / "hd_pack" / "manifest.json"
OUT_PK3 = ROOT / "BaseEF" / "z30_hd_faces.pk3"
MODEL_PATH = Path(os.environ.get("DAT_X2_MODEL", "models/DAT_x2.pth"))

KEYWORDS = ("face", "head", "hair", "eye", "mouth", "skin", "icon_")
BLEND_DAT = 0.65


def pil_to_tensor(rgb: Image.Image, device: torch.device) -> torch.Tensor:
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    t = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device)
    return t


def tensor_to_pil(t: torch.Tensor) -> Image.Image:
    arr = t.squeeze(0).detach().clamp(0.0, 1.0).permute(1, 2, 0).float().cpu().numpy()
    return Image.fromarray((arr * 255.0 + 0.5).astype(np.uint8), mode="RGB")


def save_tga_rle_rgba(img: Image.Image, buf: io.BytesIO) -> None:
    """Save RGBA TGA with explicit descriptor byte 0x08 (8-bit alpha) so engine keeps alpha."""
    rgba = img.convert("RGBA")
    rgba.save(buf, format="TGA", compression="tga_rle")
    raw = bytearray(buf.getvalue())
    if len(raw) >= 18 and raw[16] == 32:
        # Preserve top-left origin bit (0x20) if set, force alpha depth = 8 (0x08)
        raw[17] = (raw[17] & 0xF0) | 0x08
    buf.seek(0)
    buf.truncate(0)
    buf.write(raw)


def encode_image(img: Image.Image, ext: str, has_alpha: bool) -> bytes:
    buf = io.BytesIO()
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(buf, format="JPEG", quality=95, subsampling=0)
    elif ext == ".tga":
        if has_alpha:
            save_tga_rle_rgba(img, buf)
        else:
            img.convert("RGB").save(buf, format="TGA", compression="tga_rle")
    elif ext == ".png":
        img.save(buf, format="PNG")
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def main() -> int:
    if not MANIFEST.is_file():
        sys.exit(f"ERROR: manifest not found: {MANIFEST}")
    if not MODEL_PATH.is_file():
        sys.exit(f"ERROR: DAT_x2 model not found: {MODEL_PATH}")

    meta = json.loads(MANIFEST.read_text(encoding="utf-8"))
    selected = [
        item for item in meta
        if item.get("bucket") != "skip"
        and item["path"].lower().startswith("models/players/")
        and any(k in item["path"].lower() for k in KEYWORDS)
    ]
    print(f"Selected {len(selected)} character face/head textures from manifest")
    if not selected:
        return 1

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Loading {MODEL_PATH.name} on {device} (fp32)...")
    model = spandrel.ModelLoader().load_from_file(str(MODEL_PATH)).to(device).eval()

    t0 = time.time()
    tmp_pk3 = OUT_PK3.with_suffix(".pk3.tmp")
    written = 0
    errors = 0

    with zipfile.ZipFile(tmp_pk3, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for idx, item in enumerate(selected, start=1):
            rel = item["path"]
            src = RAW_DIR / rel
            if not src.is_file():
                errors += 1
                continue
            ext = Path(rel).suffix.lower()
            try:
                with Image.open(src) as im:
                    im.load()
                    has_alpha = im.mode in ("RGBA", "LA") and im.getchannel("A").getextrema()[0] < 255
                    # Honor TGA alpha descriptor edge case using manifest flag if present
                    if item.get("alpha"):
                        has_alpha = True
                    rgb = im.convert("RGB")
                    alpha = im.getchannel("A") if has_alpha and "A" in im.getbands() else None

                target_size = (rgb.width * 2, rgb.height * 2)
                lanczos_2x = rgb.resize(target_size, Image.Resampling.LANCZOS)

                with torch.inference_mode():
                    out_t = model(pil_to_tensor(rgb, device))
                dat_2x = tensor_to_pil(out_t)
                if dat_2x.size != target_size:
                    dat_2x = dat_2x.resize(target_size, Image.Resampling.LANCZOS)

                blended = Image.blend(lanczos_2x, dat_2x, BLEND_DAT)
                if alpha is not None:
                    alpha_2x = alpha.resize(target_size, Image.Resampling.LANCZOS)
                    out_img = Image.merge("RGBA", (*blended.split(), alpha_2x))
                else:
                    out_img = blended

                zf.writestr(rel, encode_image(out_img, ext, has_alpha))
                written += 1
            except Exception as exc:
                errors += 1
                print(f"  FAIL {rel}: {exc}")

            if idx % 100 == 0 or idx == len(selected):
                elapsed = time.time() - t0
                print(f"  [{idx:3d}/{len(selected)}] written={written} errors={errors} ({elapsed:.1f}s)")

    tmp_pk3.replace(OUT_PK3)
    size_mb = OUT_PK3.stat().st_size / (1024 * 1024)
    print(f"\nWrote {OUT_PK3} ({size_mb:.2f} MB, {written} files, {errors} errors, {time.time()-t0:.1f}s)")
    return 0 if errors == 0 and written >= 500 else 1


if __name__ == "__main__":
    sys.exit(main())
