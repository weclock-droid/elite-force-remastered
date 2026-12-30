import os
#!/usr/bin/env python3
"""Pure-Python converter: Star Trek: Elite Force II (SKL v4 .skb + .tik + .dds)
weapon models -> Star Trek: Voyager - Elite Force (IDP3 v15 .md3 + .tga + .shader)
packed into BaseEF/zz_ef2_weapons.pk3.

CPU-only, zero GPU usage. Read-only access to the EF2 GOG install.
"""
from __future__ import annotations

import io
import math
import pathlib
import re
import struct
import sys
import zipfile
from dataclasses import dataclass, field

from PIL import Image

EF2_BASE = pathlib.Path(r"G:\games\Star Trek Elite Force II\base")
EF1_BASE = pathlib.Path(os.environ.get("EF1_BASE", str(pathlib.Path(__file__).resolve().parent.parent / "BaseEF")))
OUT_PK3 = EF1_BASE / "z21_ef2_weapons.pk3"

WEAPONS = [
    ("prifle",    "models/weapons/worldmodel-compressionrifle.tik", ["models/weapons2/prifle/prifle.md3",       "models/weapons2/prifle/prifle_w.md3"]),
    ("phaser",    "models/weapons/worldmodel-phaser.tik",           ["models/weapons2/phaser/phaser.md3",       "models/weapons2/phaser/phaser_w.md3"]),
    ("imod",      "models/weapons/worldmodel-IMod.tik",             ["models/weapons2/imod/imod2.md3",          "models/weapons2/imod/imod2_w.md3"]),
    ("launcher",  "models/weapons/worldmodel-grenadelauncher.tik",  ["models/weapons2/launcher/launcher.md3",   "models/weapons2/launcher/launcher_w.md3"]),
    ("tpd",       "models/weapons/worldmodel-tetryon.tik",          ["models/weapons2/tpd/tpd.md3",             "models/weapons2/tpd/tpd_w.md3"]),
    ("q_burst",   "models/weapons/worldmodel-photon.tik",           ["models/weapons2/q_burst/q_burst.md3",     "models/weapons2/q_burst/q_burst_w.md3"]),
    ("tricorder", "models/weapons/worldmodel-tricorder.tik",        ["models/weapons2/tricorder/tricorder.md3", "models/weapons2/tricorder/tricorder_w.md3"]),
]


class PakIndex:
    """Case-insensitive virtual filesystem over sorted pak*.pk3 files (later pak wins)."""

    def __init__(self, base_dir: pathlib.Path) -> None:
        self.paks = sorted(base_dir.glob("pak*.pk3"), key=lambda p: p.name.lower())
        self.entries: dict[str, tuple[pathlib.Path, str]] = {}
        for pak in self.paks:
            with zipfile.ZipFile(pak, "r") as zf:
                for n in zf.namelist():
                    if not n.endswith("/"):
                        self.entries[n.lower().replace("\\", "/")] = (pak, n)

    def read(self, path: str) -> bytes | None:
        key = path.lower().replace("\\", "/")
        hit = self.entries.get(key)
        if not hit:
            return None
        pak, orig = hit
        with zipfile.ZipFile(pak, "r") as zf:
            return zf.read(orig)

    def find_texture(self, tex_path: str) -> tuple[str, bytes] | None:
        clean = tex_path.lower().replace("\\", "/").lstrip("/")
        stem = str(pathlib.PurePosixPath(clean).with_suffix(""))
        for ext in (".dds", ".tga", ".jpg", ".jpeg", ".png"):
            cand = stem + ext
            data = self.read(cand)
            if data is not None:
                return cand, data
        return None


def parse_ef2_shaders(ef2: PakIndex) -> dict[str, dict]:
    """Parse EF2 scripts/*.shader -> { shader_name_lower: { 'map': path, 'glow': path|None, 'alpha': bool } }."""
    shaders: dict[str, dict] = {}
    shader_files = [k for k in ef2.entries if (k.startswith("shaders/") or k.startswith("scripts/")) and k.endswith(".shader")]
    for sf in sorted(shader_files):
        raw = ef2.read(sf)
        if not raw:
            continue
        text = raw.decode("latin1", errors="ignore")
        # Strip // comments
        text = re.sub(r"//.*", "", text)
        i = 0
        n = len(text)
        while i < n:
            brace = text.find("{", i)
            if brace < 0:
                break
            name = text[i:brace].strip().splitlines()
            if not name:
                i = brace + 1
                continue
            shader_name = name[-1].strip().lower()
            # Match balanced braces
            depth = 1
            j = brace + 1
            while j < n and depth > 0:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            body = text[brace + 1 : j - 1]
            i = j

            info: dict = {"map": None, "glow": None, "alpha": False}
            # Extract stages { ... }
            for sm in re.finditer(r"\{([^{}]*)\}", body):
                stage = sm.group(1)
                mm = re.search(r"(?im)^\s*(?:clampmap|map)\s+([^\s]+)", stage)
                if not mm:
                    continue
                tex = mm.group(1).strip().strip('"')
                tl = tex.lower()
                if tl.startswith("$") or "env" in tl or "chrome" in tl or "specular" in tl:
                    continue
                if re.search(r"(?i)blendfunc\s+(?:add|gl_one\s+gl_one)", stage):
                    if info["glow"] is None:
                        info["glow"] = tex
                else:
                    if info["map"] is None:
                        info["map"] = tex
                        if re.search(r"(?i)(blendfunc\s+blend|alphafunc|gl_src_alpha)", stage):
                            info["alpha"] = True
            if info["map"] is None and info["glow"] is not None:
                info["map"] = info["glow"]
                info["glow"] = None
            if info["map"] is not None:
                shaders[shader_name] = info
    return shaders


def parse_tik(text: str) -> dict:
    """Parse setup block of an EF2 .tik file, taking only the first shader per surface."""
    clean = re.sub(r"//.*", "", text)
    m = re.search(r"(?is)\bsetup\s*\{(.*?)\}", clean)
    if not m:
        raise ValueError("No setup block in .tik")
    body = m.group(1)
    path = ""
    texpath = ""
    skelmodel = ""
    scale = 1.0
    surfaces: dict[str, str] = {}
    for line in body.splitlines():
        toks = line.strip().split()
        if not toks:
            continue
        k = toks[0].lower()
        if k == "path" and len(toks) >= 2:
            path = toks[1].replace("\\", "/").strip("/")
        elif k == "texturepath" and len(toks) >= 2:
            texpath = toks[1].replace("\\", "/").strip("/")
        elif k == "skelmodel" and len(toks) >= 2:
            skelmodel = toks[1].replace("\\", "/")
        elif k == "scale" and len(toks) >= 2:
            try:
                scale = float(toks[1])
            except ValueError:
                pass
        elif k == "surface" and len(toks) >= 4 and toks[2].lower() == "shader":
            sname = toks[1].lower()
            if sname not in surfaces:
                surfaces[sname] = toks[3].lower().replace("\\", "/")
    return {"path": path, "texturepath": texpath, "skelmodel": skelmodel, "scale": scale, "surfaces": surfaces}


@dataclass
class Surface:
    name: str
    shader_name: str
    verts: list[tuple[float, float, float]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    uvs: list[tuple[float, float]] = field(default_factory=list)
    tris: list[tuple[int, int, int]] = field(default_factory=list)


def parse_skb_v4(data: bytes) -> tuple[int, list[Surface]]:
    """Parse EF2 SKL v4 (.skb) file into list of Surfaces."""
    ident, ver, name_raw = struct.unpack_from("<4sI64s", data, 0)
    if ident != b"SKL " or ver != 4:
        raise ValueError(f"Unsupported SKB header: {ident!r} v{ver}")
    num_surfs, num_bones, ofs_bones, ofs_surfs, ofs_end = struct.unpack_from("<5i", data, 72)
    surfs: list[Surface] = []
    ofs = ofs_surfs
    for _ in range(num_surfs):
        s_ident, s_name_raw = struct.unpack_from("<4s64s", data, ofs)
        if s_ident != b"SKL ":
            raise ValueError(f"Bad surface ident {s_ident!r} at {ofs}")
        n_tris, n_verts, min_lod, ofs_tris, ofs_verts, ofs_collapse, s_end = struct.unpack_from("<7i", data, ofs + 68)
        s_name = s_name_raw.split(b"\0", 1)[0].decode("latin1", errors="ignore").lower()

        tris: list[tuple[int, int, int]] = []
        t_pos = ofs + ofs_tris
        for t in range(n_tris):
            tris.append(struct.unpack_from("<3i", data, t_pos + t * 12))

        verts: list[tuple[float, float, float]] = []
        norms: list[tuple[float, float, float]] = []
        uvs: list[tuple[float, float]] = []
        v_pos = ofs + ofs_verts
        for _v in range(n_verts):
            nx, ny, nz, u, v, n_weights = struct.unpack_from("<3f2fi", data, v_pos)
            v_pos += 24
            px = py = pz = 0.0
            for _w in range(n_weights):
                _bidx, bweight, ox, oy, oz = struct.unpack_from("<if3f", data, v_pos)
                v_pos += 20
                px += bweight * ox
                py += bweight * oy
                pz += bweight * oz
            # Rotate EF2 coordinates (+X forward, +Y up, +Z right) -> EF1 MD3 (+X forward, +Y left, +Z up)
            # Right-handed +90° rotation around X (determinant +1, preserves triangle winding).
            verts.append((px, -pz, py))
            norms.append((nx, -nz, ny))
            uvs.append((u, v))

        surfs.append(Surface(name=s_name, shader_name="", verts=verts, normals=norms, uvs=uvs, tris=tris))
        ofs += s_end
    return num_bones, surfs


def mat3_transpose(m: list[list[float]]) -> list[list[float]]:
    return [[m[j][i] for j in range(3)] for i in range(3)]


def mat3_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mat3_apply(m: list[list[float]], v: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def mat3_rot_z(yaw: float) -> list[list[float]]:
    c, s = math.cos(yaw), math.sin(yaw)
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def mat3_rot_y_up(pitch: float) -> list[list[float]]:
    c, s = math.cos(pitch), math.sin(pitch)
    return [[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]]


def rotate_surfs(surfs: list[Surface], mat: list[list[float]]) -> list[Surface]:
    rotated: list[Surface] = []
    for s in surfs:
        new_verts = [mat3_apply(mat, v) for v in s.verts]
        new_norms = [mat3_apply(mat, n) for n in s.normals]
        rotated.append(Surface(name=s.name, shader_name=s.shader_name, verts=new_verts, normals=new_norms, uvs=s.uvs, tris=s.tris))
    return rotated


def read_md3_hand_tag(data: bytes) -> tuple[tuple[float, float, float], list[tuple[float, float, float]]] | None:
    ident, ver = struct.unpack_from("<4si", data, 0)
    if ident != b"IDP3" or ver != 15:
        raise ValueError(f"Unsupported MD3 {ident!r} v{ver}")
    _n_frames, n_tags, _n_surfs = struct.unpack_from("<iii", data, 76)
    _ofs_frames, ofs_tags, _ofs_surfs = struct.unpack_from("<iii", data, 92)
    for t in range(n_tags):
        t_ofs = ofs_tags + t * 112
        tname = data[t_ofs : t_ofs + 64].split(b"\0", 1)[0]
        if tname == b"tag_weapon":
            origin = struct.unpack_from("<3f", data, t_ofs + 64)
            ax = [struct.unpack_from("<3f", data, t_ofs + 76 + j * 12) for j in range(3)]
            return origin, ax
    return None


def read_md3_mesh_direction(data: bytes) -> tuple[float, float]:
    ident, ver = struct.unpack_from("<4si", data, 0)
    if ident != b"IDP3" or ver != 15:
        raise ValueError(f"Unsupported MD3 {ident!r} v{ver}")
    _n_frames, _n_tags, n_surfs = struct.unpack_from("<iii", data, 76)
    _ofs_frames, _ofs_tags, ofs_surfs = struct.unpack_from("<iii", data, 92)
    ofs = ofs_surfs
    pts: list[tuple[float, float, float]] = []
    for _ in range(n_surfs):
        n_verts, _n_tris = struct.unpack_from("<ii", data, ofs + 80)
        ofs_xyz, ofs_end = struct.unpack_from("<ii", data, ofs + 100)
        for v in range(n_verts):
            ix, iy, iz, _ = struct.unpack_from("<3hH", data, ofs + ofs_xyz + v * 8)
            pts.append((ix / 64.0, iy / 64.0, iz / 64.0))
        ofs += ofs_end
    xs = [p[0] for p in pts]
    xmin, xmax = min(xs), max(xs)
    rear = [p for p in pts if p[0] <= xmin + 0.2 * (xmax - xmin)]
    front = [p for p in pts if p[0] >= xmax - 0.2 * (xmax - xmin)]
    rc = [sum(p[i] for p in rear) / len(rear) for i in range(3)]
    fc = [sum(p[i] for p in front) / len(front) for i in range(3)]
    dx, dy, dz = fc[0] - rc[0], fc[1] - rc[1], fc[2] - rc[2]
    return math.atan2(dy, dx), math.atan2(dz, math.hypot(dx, dy))


def read_md3_meta(data: bytes) -> dict:
    ident, ver, mname, flags, n_frames, n_tags, n_surfs, n_skins, ofs_frames, ofs_tags, ofs_surfs, ofs_end = struct.unpack_from("<4si64s9i", data, 0)
    if ident != b"IDP3" or ver != 15:
        raise ValueError(f"Unsupported MD3 {ident!r} v{ver}")
    bmin = struct.unpack_from("<3f", data, ofs_frames)
    bmax = struct.unpack_from("<3f", data, ofs_frames + 12)
    tags = []
    for t in range(n_tags):
        t_ofs = ofs_tags + t * 112
        tname = data[t_ofs : t_ofs + 64].split(b"\0", 1)[0]
        origin = struct.unpack_from("<3f", data, t_ofs + 64)
        axis = struct.unpack_from("<9f", data, t_ofs + 76)
        tags.append((tname, origin, axis))
    return {"bmin": bmin, "bmax": bmax, "tags": tags}


def encode_normal_md3(nx: float, ny: float, nz: float) -> int:
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length > 1e-6:
        nx /= length
        ny /= length
        nz /= length
    else:
        nx, ny, nz = 0.0, 0.0, 1.0
    if nx == 0.0 and ny == 0.0:
        lat = 0 if nz > 0 else 128
        lng = 0
    else:
        lng = int(math.atan2(ny, nx) * 255.0 / (2.0 * math.pi)) & 255
        lat = int(math.acos(max(-1.0, min(1.0, nz))) * 255.0 / (2.0 * math.pi)) & 255
    return (lng << 8) | lat


def write_md3(name: str, surfs: list[Surface], tags: list[tuple[bytes, tuple, tuple]]) -> bytes:
    # Compute frame bounds
    xs = [p[0] for s in surfs for p in s.verts]
    ys = [p[1] for s in surfs for p in s.verts]
    zs = [p[2] for s in surfs for p in s.verts]
    bmin = (min(xs), min(ys), min(zs))
    bmax = (max(xs), max(ys), max(zs))
    cx = (bmin[0] + bmax[0]) * 0.5
    cy = (bmin[1] + bmax[1]) * 0.5
    cz = (bmin[2] + bmax[2]) * 0.5
    radius = max(math.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2) for x, y, z in zip(xs, ys, zs))

    header_size = 108
    frame_size = 56
    tags_size = len(tags) * 112
    ofs_frames = header_size
    ofs_tags = ofs_frames + frame_size
    ofs_surfs = ofs_tags + tags_size

    surf_blobs = bytearray()
    for s in surfs:
        s_header = 108
        s_shader_size = 68  # 1 shader
        s_tris_size = len(s.tris) * 12
        s_st_size = len(s.verts) * 8
        s_xyz_size = len(s.verts) * 8
        s_ofs_shaders = s_header
        s_ofs_tris = s_ofs_shaders + s_shader_size
        s_ofs_st = s_ofs_tris + s_tris_size
        s_ofs_xyz = s_ofs_st + s_st_size
        s_ofs_end = s_ofs_xyz + s_xyz_size

        sname_b = s.name.encode("latin1")[:63].ljust(64, b"\0")
        sh_b = s.shader_name.encode("latin1")[:63].ljust(64, b"\0")

        surf_blobs += struct.pack(
            "<4s64s10i",
            b"IDP3",
            sname_b,
            0,  # flags
            1,  # numFrames
            1,  # numShaders
            len(s.verts),
            len(s.tris),
            s_ofs_tris,
            s_ofs_shaders,
            s_ofs_st,
            s_ofs_xyz,
            s_ofs_end,
        )
        surf_blobs += struct.pack("<64si", sh_b, 0)
        for i0, i1, i2 in s.tris:
            surf_blobs += struct.pack("<3i", i0, i1, i2)
        for u, v in s.uvs:
            surf_blobs += struct.pack("<2f", u, v)
        for (px, py, pz), (nx, ny, nz) in zip(s.verts, s.normals):
            ix = max(-32767, min(32767, int(round(px * 64.0))))
            iy = max(-32767, min(32767, int(round(py * 64.0))))
            iz = max(-32767, min(32767, int(round(pz * 64.0))))
            enc_n = encode_normal_md3(nx, ny, nz)
            surf_blobs += struct.pack("<3hH", ix, iy, iz, enc_n)

    ofs_end = ofs_surfs + len(surf_blobs)
    mname_b = name.encode("latin1")[:63].ljust(64, b"\0")
    out = bytearray()
    out += struct.pack(
        "<4si64s9i",
        b"IDP3",
        15,
        mname_b,
        0,  # flags
        1,  # numFrames
        len(tags),
        len(surfs),
        0,  # numSkins
        ofs_frames,
        ofs_tags,
        ofs_surfs,
        ofs_end,
    )
    out += struct.pack("<3f3f3ff16s", *bmin, *bmax, cx, cy, cz, radius, b"ef2_conv\0")
    for tname, origin, axis in tags:
        out += struct.pack("<64s3f9f", tname[:63].ljust(64, b"\0"), *origin, *axis)
    out += surf_blobs
    return bytes(out)


def align_surfs_to_ef1(
    surfs: list[Surface],
    ef1_bmin: tuple,
    ef1_bmax: tuple,
    tags: list[tuple[bytes, tuple, tuple]],
    wname: str,
    rot_mat: list[list[float]] | None = None,
) -> list[Surface]:
    all_pts = [p for s in surfs for p in s.verts]
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    zs = [p[2] for p in all_pts]
    smin = (min(xs), min(ys), min(zs))
    smax = (max(xs), max(ys), max(zs))
    ef2_len = max(smax[0] - smin[0], 1e-4)
    ssize = (smax[0] - smin[0], smax[1] - smin[1], smax[2] - smin[2])
    esize = (ef1_bmax[0] - ef1_bmin[0], ef1_bmax[1] - ef1_bmin[1], ef1_bmax[2] - ef1_bmin[2])

    flash_origin = None
    if wname != "tricorder":
        for tname, origin, _axis in tags:
            if tname.lower() == b"tag_flash":
                flash_origin = origin
                break

    if flash_origin is not None:
        max_x = smax[0]
        tip_pts = [p for p in all_pts if p[0] >= max_x - (max_x - smin[0]) * 0.08]
        tip_local = (
            max_x,
            sum(p[1] for p in tip_pts) / len(tip_pts),
            sum(p[2] for p in tip_pts) / len(tip_pts),
        )
        if rot_mat is not None:
            surfs = rotate_surfs(surfs, rot_mat)
            tip_rot = mat3_apply(rot_mat, tip_local)
        else:
            tip_rot = tip_local
        scale = max(esize) / ef2_len
        dx = flash_origin[0] - tip_rot[0] * scale
        dy = flash_origin[1] - tip_rot[1] * scale
        dz = flash_origin[2] - tip_rot[2] * scale
        aligned: list[Surface] = []
        for s in surfs:
            new_verts = [(px * scale + dx, py * scale + dy, pz * scale + dz) for px, py, pz in s.verts]
            aligned.append(Surface(name=s.name, shader_name=s.shader_name, verts=new_verts, normals=s.normals, uvs=s.uvs, tris=s.tris))
        return aligned

    scale = max(esize) / max(max(ssize), 1e-4)
    sc = ((smin[0] + smax[0]) * 0.5, (smin[1] + smax[1]) * 0.5, (smin[2] + smax[2]) * 0.5)
    ec = ((ef1_bmin[0] + ef1_bmax[0]) * 0.5, (ef1_bmin[1] + ef1_bmax[1]) * 0.5, (ef1_bmin[2] + ef1_bmax[2]) * 0.5)

    aligned = []
    for s in surfs:
        new_verts = [
            (
                (px - sc[0]) * scale + ec[0],
                (py - sc[1]) * scale + ec[1],
                (pz - sc[2]) * scale + ec[2],
            )
            for px, py, pz in s.verts
        ]
        aligned.append(Surface(name=s.name, shader_name=s.shader_name, verts=new_verts, normals=s.normals, uvs=s.uvs, tris=s.tris))
    return aligned


def main() -> int:
    print("Indexing EF2 and EF1 pak archives...")
    ef2 = PakIndex(EF2_BASE)
    ef1 = PakIndex(EF1_BASE)
    ef2_shaders = parse_ef2_shaders(ef2)
    print(f"Parsed {len(ef2_shaders)} EF2 shader definitions")

    shader_out_blocks: list[str] = []
    written_tex: set[str] = set()
    pk3_files: dict[str, bytes] = {}
    summary: list[tuple] = []

    for wname, tik_path, ef1_targets in WEAPONS:
        tik_raw = ef2.read(tik_path)
        if not tik_raw:
            print(f"SKIP {wname}: missing {tik_path}")
            continue
        tik = parse_tik(tik_raw.decode("latin1", errors="ignore"))
        skb_path = f"{tik['path']}/{tik['skelmodel']}"
        skb_raw = ef2.read(skb_path)
        if not skb_raw:
            print(f"SKIP {wname}: missing {skb_path}")
            continue

        num_bones, all_surfs = parse_skb_v4(skb_raw)
        valid_surfs: list[Surface] = []
        for s in all_surfs:
            sh = tik["surfaces"].get(s.name, "")
            if not sh or "empty" in sh or "hands" in sh or "wrist_screen" in sh:
                continue
            if len(s.tris) <= 1 and len(s.verts) <= 3:
                continue

            # Resolve EF2 shader -> diffuse (+ optional glow) texture
            sh_info = ef2_shaders.get(sh)
            diffuse_src = sh_info["map"] if sh_info else sh
            glow_src = sh_info["glow"] if sh_info else None
            # EF2 stores specular/gloss masks in weapon diffuse alpha channels; treat base stages as opaque RGB
            has_alpha = False

            tex_hit = ef2.find_texture(diffuse_src)
            if not tex_hit and tik["texturepath"]:
                base_name = pathlib.PurePosixPath(diffuse_src).name
                tex_hit = ef2.find_texture(f"{tik['texturepath']}/{base_name}")
            if not tex_hit:
                base_name = pathlib.PurePosixPath(diffuse_src).name
                tex_hit = ef2.find_texture(f"{tik['path']}/{base_name}")
            if not tex_hit:
                print(f"  WARN {wname}/{s.name}: texture not found for shader '{sh}' (map='{diffuse_src}')")
                continue

            found_path, tex_bytes = tex_hit
            tex_stem = pathlib.PurePosixPath(found_path).stem
            ef1_shader_name = f"models/weapons2/ef2/{wname}/{tex_stem}"
            ef1_tga_path = f"{ef1_shader_name}.tga"

            if ef1_tga_path not in written_tex:
                with Image.open(io.BytesIO(tex_bytes)) as im:
                    im.load()
                    out_buf = io.BytesIO()
                    out_im = im.convert("RGBA" if has_alpha else "RGB")
                    out_im.save(out_buf, format="TGA", compression="tga_rle")
                    pk3_files[ef1_tga_path] = out_buf.getvalue()
                    written_tex.add(ef1_tga_path)

                blend = "\t\tblendFunc GL_SRC_ALPHA GL_ONE_MINUS_SRC_ALPHA\n" if has_alpha else ""
                glow_block = ""
                if glow_src:
                    glow_hit = ef2.find_texture(glow_src)
                    if glow_hit:
                        g_path, g_bytes = glow_hit
                        g_stem = pathlib.PurePosixPath(g_path).stem
                        g_tga = f"models/weapons2/ef2/{wname}/{g_stem}.tga"
                        if g_tga not in written_tex:
                            with Image.open(io.BytesIO(g_bytes)) as gim:
                                gim.load()
                                gbuf = io.BytesIO()
                                gim.convert("RGB").save(gbuf, format="TGA", compression="tga_rle")
                                pk3_files[g_tga] = gbuf.getvalue()
                                written_tex.add(g_tga)
                        glow_block = f"\t{{\n\t\tmap {g_tga}\n\t\tblendFunc GL_ONE GL_ONE\n\t\trgbGen identity\n\t}}\n"

                shader_out_blocks.append(
                    f"{ef1_shader_name}\n{{\n"
                    f"\tcull none\n"
                    f"\t{{\n\t\tmap {ef1_tga_path}\n{blend}\t\trgbGen lightingDiffuse\n\t}}\n"
                    f"{glow_block}}}\n"
                )

            s.shader_name = ef1_shader_name
            valid_surfs.append(s)

        if not valid_surfs:
            print(f"SKIP {wname}: no usable surfaces (bones={num_bones})")
            continue

        total_tris = sum(len(s.tris) for s in valid_surfs)
        total_verts = sum(len(s.verts) for s in valid_surfs)

        for target in ef1_targets:
            ef1_raw = ef1.read(target)
            if not ef1_raw:
                print(f"  WARN missing EF1 target {target}")
                continue
            meta = read_md3_meta(ef1_raw)
            tags_out = list(meta["tags"])
            rot_mat: list[list[float]] | None = None
            hand_info: tuple[tuple[float, float, float], list[tuple[float, float, float]], list[list[float]]] | None = None
            if wname != "tricorder":
                if target.endswith("_w.md3"):
                    ef1_yaw, ef1_pitch = read_md3_mesh_direction(ef1_raw)
                    rot_mat = mat3_mul(mat3_rot_z(ef1_yaw), mat3_rot_y_up(ef1_pitch))
                else:
                    hand_path = target.replace(".md3", "_hand.md3")
                    hand_raw = ef1.read(hand_path)
                    if not hand_raw:
                        print(f"  WARN missing EF1 hand model {hand_path}")
                    else:
                        hand_tag = read_md3_hand_tag(hand_raw)
                        if hand_tag is None:
                            print(f"  WARN missing tag_weapon in {hand_path}")
                        else:
                            h_org, ax = hand_tag
                            # Columns are ax0, ax1, ax2 (local -> camera)
                            h_mat = [
                                [ax[0][0], ax[1][0], ax[2][0]],
                                [ax[0][1], ax[1][1], ax[2][1]],
                                [ax[0][2], ax[1][2], ax[2][2]],
                            ]
                            h_inv = mat3_transpose(h_mat)
                            hand_info = (h_org, ax, h_inv)
                            r_aim = mat3_mul(mat3_rot_z(math.radians(2.0)), mat3_rot_y_up(math.radians(1.5)))
                            rot_mat = mat3_mul(h_inv, r_aim)
            aligned = align_surfs_to_ef1(valid_surfs, meta["bmin"], meta["bmax"], tags_out, wname, rot_mat=rot_mat)
            if hand_info is not None:
                h_org, ax, h_inv = hand_info
                min_cam_x = min(
                    h_org[0] + p[0] * ax[0][0] + p[1] * ax[1][0] + p[2] * ax[2][0]
                    for s in aligned for p in s.verts
                )
                if min_cam_x < 4.6:
                    shift_cam_x = 4.6 - min_cam_x
                    # Preserve bottom-right FPS framing as the gun shifts forward past r_znear
                    shift_cam_y = -shift_cam_x * 0.40
                    shift_cam_z = -shift_cam_x * 0.10
                    dx, dy, dz = mat3_apply(h_inv, (shift_cam_x, shift_cam_y, shift_cam_z))
                    aligned = [
                        Surface(
                            name=s.name,
                            shader_name=s.shader_name,
                            verts=[(px + dx, py + dy, pz + dz) for px, py, pz in s.verts],
                            normals=s.normals,
                            uvs=s.uvs,
                            tris=s.tris,
                        )
                        for s in aligned
                    ]
                    tags_out = [
                        (tname, (org[0] + dx, org[1] + dy, org[2] + dz), tax)
                        if tname.lower() == b"tag_flash" else (tname, org, tax)
                        for tname, org, tax in tags_out
                    ]
            md3_bytes = write_md3(target, aligned, tags_out)
            pk3_files[target] = md3_bytes

        summary.append((wname, num_bones, len(valid_surfs), total_verts, total_tris, len(ef1_targets)))
        print(f"OK {wname:10s}: bones={num_bones} surfs={len(valid_surfs)} verts={total_verts:4d} tris={total_tris:4d} -> {ef1_targets}")

    pk3_files["scripts/zz_ef2_weapons.shader"] = "\n".join(shader_out_blocks).encode("utf-8")

    tmp = OUT_PK3.with_suffix(".pk3.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for arc, data in sorted(pk3_files.items()):
            zf.writestr(arc, data)
    tmp.replace(OUT_PK3)

    size_mb = OUT_PK3.stat().st_size / (1024 * 1024)
    print(f"\nWrote {OUT_PK3} ({size_mb:.2f} MB, {len(pk3_files)} files, {len(written_tex)} textures, {len(summary)} weapons)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
