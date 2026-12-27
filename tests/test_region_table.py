"""The region table stays consistent and keeps the NA release as the default.

Checks config/regions.json, scripts/tj_region.py (address translation and header
generation) and, when input/EBOOT.ELF is present, that the committed
src/tj_region_config.h was generated for that exact ELF.
"""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tj_region  # noqa: E402

HEX8 = re.compile(r"^[0-9A-F]{8}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def addresses(value):
    if isinstance(value, str) and HEX8.match(value):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from addresses(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from addresses(item)


def check_table():
    cfg = tj_region.load_config()
    regions = cfg["regions"]
    assert cfg["default_region"] in regions, "default region must exist"
    assert len(regions) >= 2, "expected the NA and Asian releases"
    for key, reg in regions.items():
        for field in ("title_ids", "aliases", "name", "eboot_sha256", "elf_sha256",
                      "elf_size", "toc", "code_end", "data_end", "name_table",
                      "descriptor_ranges", "spu_images", "vector_compare",
                      "vector_minmax", "ref_wait", "hooks", "data", "address_map"):
            assert field in reg, (key, "missing", field)
        assert HEX64.match(reg["elf_sha256"]) and HEX64.match(reg["eboot_sha256"]), key
        assert key in reg["title_ids"], (key, "title id list must include the key")
        assert reg["toc"] in reg["address_map"], (key, "TOC must be mapped")
        amap = reg["address_map"]
        assert all(HEX8.match(k) and HEX8.match(v) for k, v in amap.items()), key
        for addr in addresses(reg["hooks"]):
            assert addr in amap.values(), (key, "hook address not in address_map", addr)
        for field in ("starter_opd", "worker_opd", "starter_link_ea", "profile_link_ea"):
            assert reg["data"]["save_probe"][field] in amap.values(), \
                (key, "save probe address is not a mapped target", field)
        prefix = reg["data"]["savedata_dir_prefix"]
        assert any(tid in prefix for tid in reg["title_ids"]), (key, prefix)
        assert len(reg["spu_images"]) == 18, (key, len(reg["spu_images"]))
        assert len(reg["ref_wait"]["callees"]) == 3, key
        assert int(reg["ref_wait"]["start"], 16) == int(reg["ref_wait"]["func"], 16), key
        vector = reg["vector_compare"]
        assert vector["expected"] == {"==": 423, ">=": 19, ">": 136}, key
        assert vector["sentinel"] in amap.values(), (key, "vector sentinel must be mapped")
        assert (ROOT / vector["manifest"]).exists(), vector["manifest"]

    # The NA entry is the identity mapping: untouched upstream addresses.
    na = regions[cfg["default_region"]]
    assert all(k == v for k, v in na["address_map"].items()), "NA map must be identity"
    assert na["hooks"]["font_queue"] == "001C0540"
    assert na["hooks"]["scene_join_lr"] == "001F0EBC"
    assert na["data"]["savedata_dir_prefix"] == "NPUA80523-AUTO-"

    # SPU images are the same blobs in both releases, only the offsets move.
    names = sorted(next(iter(regions.values()))["spu_images"])
    for key, reg in regions.items():
        assert sorted(reg["spu_images"]) == names, key
    for name in names:
        assert len({reg["spu_images"][name][1] for reg in regions.values()}) == 1, name

    asia = regions["NPHA80203"]
    assert asia["hooks"]["font_queue"] == "001C02CC"
    assert asia["hooks"]["scene_join_lr"] == "001F0950"
    assert asia["data"]["savedata_dir_prefix"] == "BCAS20233-AUTO-"
    assert asia["address_map"]["00198590"] == "0019838C"
    assert asia["address_map"]["0015F20C"] == "0015F008"
    assert "BCAS20233" in asia["title_ids"]
    return cfg


def check_translation(cfg):
    na = tj_region.select_region(cfg and cfg["default_region"])
    asia = tj_region.select_region("NPHA80203")
    assert tj_region.translate_hex(na, "001F8C4C") == "001F8C4C"
    assert tj_region.translate_hex(asia, "001F8C4C") == "001F86D8"
    assert tj_region.translate_hex(asia, "99778866") == "99778866"
    assert tj_region.translate_text(na, "func_001C0540 loc_001C05C4 0x00198590") == \
        "func_001C0540 loc_001C05C4 0x00198590"
    assert tj_region.translate_text(asia, "ctx->lr = 0x001F8C4C; func_001C0540(ctx); goto loc_001C05C4;") == \
        "ctx->lr = 0x001F86D8; func_001C02CC(ctx); goto loc_001C0350;"
    # Longer hex runs are not 8-digit addresses and must stay untouched.
    assert tj_region.translate_text(asia, "0x001F8C4C0 123456789") == "0x001F8C4C0 123456789"
    assert tj_region.find_region_key(cfg, "BCAS20233") == "NPHA80203"
    assert tj_region.find_region_key(cfg, "nphA80203") == "NPHA80203"
    assert tj_region.find_region_key(cfg, "NOPE") is None


def check_header(cfg):
    asia = tj_region.select_region("NPHA80203")
    header = tj_region.header_text(asia)
    assert '#define TJ_REGION_KEY "NPHA80203"' in header
    assert '#define TJ_REGION_TITLE_ID_LIST "NPHA80203", "BCAS20233"' in header
    assert '#define TJ_REGION_SAVEDATA_PREFIX "BCAS20233-AUTO-"' in header
    assert "#define TJ_SCENE_JOIN_LR 0x001F0950u" in header
    assert "#define TJ_REGION_DEFAULT_LANG 10" in header
    assert "#define TJ_FADE_GFX_TOC_OFF (-0xC98)" in header
    na = tj_region.select_region(cfg["default_region"])
    na_header = tj_region.header_text(na)
    assert "#define TJ_SCENE_JOIN_LR 0x001F0EBCu" in na_header
    assert "#define TJ_FADE_GFX_TOC_OFF (-0xC80)" in na_header
    assert '#define TJ_REGION_SAVEDATA_PREFIX "NPUA80523-AUTO-"' in na_header

    elf = ROOT / "input" / "EBOOT.ELF"
    if elf.exists():
        key = tj_region.region_from_elf(cfg, elf)
        assert key, "input/EBOOT.ELF does not match any region entry"
        current = tj_region.select_region(required=False)
        assert current["key"] == key, (current["key"], key)
        on_disk = (ROOT / "src" / "tj_region_config.h").read_text(encoding="utf-8")
        assert on_disk == tj_region.header_text(current), \
            "src/tj_region_config.h is stale for input/EBOOT.ELF"
        # Each configured SPU image must hash to the fingerprint the runtime
        # registry (src/gen/spu_workloads.c) pins for that job.
        registry = (ROOT / "src" / "gen" / "spu_workloads.c").read_text(encoding="utf-8")
        expected = {name.lower(): int(fp, 16) for name, fp in
                    re.findall(r"#define TJ_(\w+?)_FP\s+0x([0-9A-Fa-f]+)ULL", registry)}
        data = elf.read_bytes()
        for name, (offset, size) in current["spu_images"].items():
            start = int(offset, 16)
            blob = data[start:start + size]
            h = 1469598103934665603
            for byte in blob:
                h = ((h ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
            assert h == expected[name.lower()], (name, "SPU fingerprint mismatch")
    return bool(elf.exists())


def main():
    cfg = check_table()
    check_translation(cfg)
    have_elf = check_header(cfg)
    print("PASS: %d regions; address maps, translations, header%s" %
          (len(cfg["regions"]), " and ELF identity" if have_elf else ""))


if __name__ == "__main__":
    main()
