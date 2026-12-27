#!/usr/bin/env python3
"""Region table (config/regions.json) helpers for the build pipeline.

The repository supports more than one release of Tokyo Jungle.  Everything
that differs between releases -- the EBOOT/ELF identity, section bounds,
import-name table, SPU image offsets, post-lift hook addresses and the few
runtime TOC/function pointers -- lives in config/regions.json.  The scripts
pick the region from the decrypted input/EBOOT.ELF (or --region / TJ_REGION),
and the C++ runtime uses src/tj_region_config.h, which this module writes.
"""
import hashlib
import json
import os
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "regions.json"
HEADER = ROOT / "src" / "tj_region_config.h"
INPUT_ELF = ROOT / "input" / "EBOOT.ELF"


def load_config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def region_names(cfg=None):
    cfg = cfg or load_config()
    return list(cfg["regions"].keys())


def find_region_key(cfg, name):
    if not name:
        return None
    up = name.upper()
    for key, reg in cfg["regions"].items():
        names = [key] + list(reg.get("title_ids", [])) + list(reg.get("aliases", []))
        if any(up == n.upper() for n in names):
            return key
    return None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def region_from_elf(cfg, elf_path=None):
    path = Path(elf_path) if elf_path else INPUT_ELF
    if not path.exists():
        return None
    digest = sha256_file(path)
    for key, reg in cfg["regions"].items():
        if reg.get("elf_sha256", "").lower() == digest:
            return key
    return None


def select_region(name=None, elf_path=None, required=True):
    """Return the region config dict for `name`, TJ_REGION or input/EBOOT.ELF."""
    cfg = load_config()
    key = None
    if name:
        key = find_region_key(cfg, name)
        if key is None:
            raise SystemExit(f"unknown region: {name} (have {', '.join(cfg['regions'])})")
    if key is None:
        key = find_region_key(cfg, os.environ.get("TJ_REGION"))
    if key is None:
        key = region_from_elf(cfg, elf_path)
    if key is None:
        if required:
            raise SystemExit(
                "cannot identify the game region: input/EBOOT.ELF does not match any "
                "config/regions.json entry (set TJ_REGION to one of: "
                + ", ".join(cfg["regions"]) + ")")
        key = cfg.get("default_region") or next(iter(cfg["regions"]))
    reg = dict(cfg["regions"][key])
    reg["key"] = key
    return reg


def region_from_hash(cfg, digest):
    for key, reg in cfg["regions"].items():
        if reg.get("elf_sha256", "").lower() == digest.lower():
            return key
    return None


def hexv(value, default=0):
    if value is None:
        return default
    if isinstance(value, int):
        return value
    return int(str(value), 16)


def translate_hex(reg, addr):
    """Translate a North-American 8-hex-digit address to this region."""
    up = f"{addr:08X}" if isinstance(addr, int) else str(addr).upper()
    mapped = reg.get("address_map", {}).get(up)
    return mapped if mapped else up


def translate_text(reg, text):
    """Translate every 8-hex address / func_XXXXXXXX / loc_XXXXXXXX token."""
    amap = reg.get("address_map", {})
    if not amap:
        return text

    def repl(m):
        token = m.group(0)
        prefix = ""
        body = token
        if token[:2].lower() == "0x":
            prefix, body = token[:2], token[2:]
        up = body.upper()
        new = amap.get(up)
        if new is None:
            return token
        return prefix + new

    return re.sub(r"(?:0[xX])?[0-9A-Fa-f]{8}(?![0-9A-Fa-f])", repl, text)


def _macro_hex(value):
    return f"0x{hexv(value):08X}u"


def _macro_shex(value):
    """Signed 32-bit offset macro value, e.g. -C98 -> -0xC98."""
    v = int(str(value).strip(), 16)
    if v < 0:
        return f"(-0x{-v:X})"
    return f"(0x{v:X})"


def _macros(reg):
    hooks = reg["hooks"]
    data = reg["data"]
    sp = data["save_probe"]
    title_ids = list(reg.get("title_ids", [reg["key"]]))
    lines = []
    lines.append(f'#define TJ_REGION_KEY "{reg["key"]}"')
    lines.append(f'#define TJ_REGION_TITLE_ID "{title_ids[0]}"')
    lines.append(f'#define TJ_REGION_TITLE_ID_COUNT {len(title_ids)}')
    for i, tid in enumerate(title_ids):
        lines.append(f'#define TJ_REGION_TITLE_ID_{i} "{tid}"')
    lines.append('#define TJ_REGION_TITLE_ID_LIST ' +
                 ", ".join(f'"{t}"' for t in title_ids))
    font = (data.get("default_font_candidates") or ["segoeui.ttf"])[0]
    lines.append(f'#define TJ_REGION_DEFAULT_FONT "{font}"')
    lines.append(f'#define TJ_REGION_TOC {_macro_hex(reg["toc"])}')
    lines.append(f'#define TJ_FADE_SINGLETON_TOC_OFF {_macro_hex(data["fade_singleton_toc_off"])}')
    lines.append(f'#define TJ_SCENE_JOIN_LR {_macro_hex(hooks["scene_join_lr"])}')
    lines.append(f'#define TJ_SCENE_TITLE_MENU_TOC_OFF {_macro_hex(data["scene_title_menu_toc_off"])}')
    gates = data["scene_gate_toc_offs"]
    for i, off in enumerate(gates):
        lines.append(f'#define TJ_SCENE_GATE_TOC_{i} {_macro_hex(off)}')
    lines.append(f'#define TJ_FADE_GFX_TOC_OFF {_macro_shex(data["fade_gfx_toc_off"])}')
    lines.append(f'#define TJ_TITLE_CONFIRM_MAP_TOC_OFF {_macro_hex(data["title_confirm_map_toc_off"])}')
    lines.append(f'#define TJ_TITLE_CALLBACK_HOLDER_TOC_OFF {_macro_hex(data["title_callback_holder_toc_off"])}')
    lines.append(f'#define TJ_DEPTH_OWNER_CALLER {_macro_hex(hooks["depth_owner_caller"])}')
    lines.append(f'#define TJ_TITLE_ACTOR_LR {_macro_hex(hooks["title_actor_lr"])}')
    lines.append(f'#define TJ_GEOMETRY_LR {_macro_hex(hooks["geometry_lr"])}')
    lines.append(f'#define TJ_TITLE_CALLBACK_FUNC {_macro_hex(hooks["title_callback_func"])}')
    lines.append(f'#define TJ_REGION_PHYSICS_RETURN_LR {_macro_hex(hooks["physics_return_lr"])}')
    lines.append(f'#define TJ_REGION_PHYSICS_OUTER_FUNC {_macro_hex(hooks["physics_outer_func"])}')
    lines.append(f'#define TJ_REGION_PHYSICS_OUTER_ALT_FUNC {_macro_hex(hooks["physics_outer_alt_func"])}')
    lines.append(f'#define TJ_REGION_SAVEDATA_PREFIX "{data["savedata_dir_prefix"]}"')
    lines.append(f'#define TJ_REGION_DEFAULT_LANG {int(data["default_system_lang"])}')
    lines.append(f'#define TJ_SAVE_PROBE_STARTER_OPD {_macro_hex(sp["starter_opd"])}')
    lines.append(f'#define TJ_SAVE_PROBE_WORKER_OPD {_macro_hex(sp["worker_opd"])}')
    lines.append(f'#define TJ_SAVE_PROBE_STARTER_LINK_EA {_macro_hex(sp["starter_link_ea"])}')
    lines.append(f'#define TJ_SAVE_PROBE_STARTER_CODE {_macro_hex(sp["starter_code"])}')
    lines.append(f'#define TJ_SAVE_PROBE_WORKER_CODE {_macro_hex(sp["worker_code"])}')
    lines.append(f'#define TJ_SAVE_PROBE_PROFILE_LINK_EA {_macro_hex(sp["profile_link_ea"])}')
    lines.append(f'#define TJ_SAVE_PROBE_PROFILE_OBJECT {_macro_hex(sp["profile_object"])}')
    lines.append(f'#define TJ_SAVE_PROBE_PROFILE_FLAG0 {_macro_hex(sp["profile_flag0"])}')
    lines.append(f'#define TJ_SAVE_PROBE_PROFILE_FLAG1 {_macro_hex(sp["profile_flag1"])}')
    return lines


def header_text(reg):
    lines = [
        "/* Auto-generated by scripts/tj_region.py from config/regions.json. */",
        "/* Do not edit by hand: the build pipeline rewrites this file for the",
        " * EBOOT.ELF in input/. */",
        "#pragma once",
        "",
        f"/* Region: {reg.get('name', reg['key'])} */",
        f"#define TJ_REGION_ELF_SHA256 \"{reg.get('elf_sha256', '')}\"",
    ]
    lines += _macros(reg)
    lines.append("")
    return "\n".join(lines)


def write_header(reg, path=None):
    target = Path(path) if path else HEADER
    text = header_text(reg)
    previous = target.read_text(encoding="utf-8") if target.exists() else None
    if previous != text:
        target.write_text(text, encoding="utf-8", newline="\n")
        return True
    return False


def read_segment(elf_path, vaddr, size):
    data = Path(elf_path).read_bytes()
    if data[:4] != b"\x7fELF":
        raise RuntimeError(f"{elf_path} is not an ELF")
    e_phoff = struct.unpack_from(">Q", data, 32)[0]
    e_phentsz, e_phnum = struct.unpack_from(">HH", data, 54)
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsz
        p_type, p_flags, p_offset, p_vaddr, _, p_filesz, _, _ = struct.unpack_from(
            ">IIQQQQQQ", data, off)
        if p_type != 1:
            continue
        if p_vaddr <= vaddr < p_vaddr + p_filesz:
            file_off = p_offset + (vaddr - p_vaddr)
            avail = p_filesz - (vaddr - p_vaddr)
            return data[file_off:file_off + min(size, avail)]
    raise RuntimeError(f"vaddr 0x{vaddr:X} not found in any PT_LOAD segment")


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--region", help="region key / title id (default: auto-detect input/EBOOT.ELF)")
    ap.add_argument("--write-header", action="store_true",
                    help="write src/tj_region_config.h for this region")
    ap.add_argument("--show", action="store_true", help="print the region entry as JSON")
    ap.add_argument("--list", action="store_true", help="list known regions")
    args = ap.parse_args()
    cfg = load_config()
    if args.list:
        for key, reg in cfg["regions"].items():
            print(f"{key:10s} {reg.get('name','')}  title_ids={reg.get('title_ids')}  elf={reg.get('elf_sha256','')[:16]}")
        return 0
    reg = select_region(args.region, required=not args.write_header)
    if args.show:
        print(json.dumps(reg, indent=2))
    if args.write_header:
        changed = write_header(reg)
        print(f"region {reg['key']}: src/tj_region_config.h {'updated' if changed else 'unchanged'}")
    if not args.show and not args.write_header:
        print(f"region: {reg['key']} ({reg.get('name','')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
