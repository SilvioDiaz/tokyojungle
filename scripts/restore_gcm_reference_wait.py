"""Restore only the original GCM reference fence that an old boot stub removed."""
from pathlib import Path
import argparse
import hashlib
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parents[2] / "ps3recomp" / "tools"
ELF = Path(__file__).resolve().parents[1] / "input" / "EBOOT.ELF"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tj_region  # noqa: E402

_REGION = tj_region.select_region(required=False)
_REF = _REGION["ref_wait"]
START = int(_REF["start"], 16)
END = int(_REF["end"], 16)
ORIGINAL_HASH = _REF["original_hash"]
REF_FUNC = int(_REF["func"], 16)
REF_CALLEES = [int(x, 16) for x in _REF["callees"]]
REF_LOOP_LABEL = int(_REF["loop_label"], 16)
STUB = ("void func_%08X(ppu_context* ctx) { /* OVERRIDE: lv2 wait-for-state spin "
        "(sys_timer_usleep + poll) */ ctx->gpr[3] = 0; }" % REF_FUNC).encode()


def restored_function():
    data = ELF.read_bytes()
    offset = struct.unpack_from(">Q", data, 32)[0]
    size, count = struct.unpack_from(">HH", data, 54)
    code = None
    for i in range(count):
        kind, _, file_offset, address, _, file_size, _, _ = struct.unpack_from(
            ">IIQQQQQQ", data, offset + i * size)
        if kind == 1 and address <= START and END <= address + file_size:
            code = data[file_offset + START - address:file_offset + END - address]
    if code is None or hashlib.sha256(code).hexdigest() != ORIGINAL_HASH:
        raise RuntimeError("Original GCM reference-wait code identity mismatch")
    sys.path.insert(0, str(TOOLS))
    from ppu_disasm import disassemble_bytes
    from ppu_lifter import PPULifter
    lifter = PPULifter()
    lifter.toc_base = int(_REGION["toc"], 16)
    function = lifter.lift_function(disassemble_bytes(code, START), START, END)
    if function.calls != REF_CALLEES:
        raise RuntimeError("Unexpected GCM reference-wait callees")
    return ("void func_%08X(ppu_context* ctx) {\n" % REF_FUNC +
            "\n".join(function.body_lines) + "\n}").encode()


def repair(path, apply=False):
    path = Path(path)
    original = path.read_bytes()
    signature = ("void func_%08X(ppu_context* ctx) {" % REF_FUNC).encode()
    if signature not in original:
        return 0
    if original.count(signature) != 1:
        raise RuntimeError("Ambiguous reference-wait function")
    restored = restored_function()
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    restored = restored.replace(b"\n", newline)
    if STUB not in original:
        start = original.index(signature)
        end = original.find(newline + b"}", start) + len(newline) + 1
        # A fresh lift already has the fence. Never replace another edited body.
        body = original[start:end]
        required = tuple(("func_%08X(ctx)" % c).encode() for c in REF_CALLEES) + (
            b"lv2_syscall(ctx)", ("loc_%08X:" % REF_LOOP_LABEL).encode())
        if not all(part in body for part in required):
            raise RuntimeError("Unrecognized reference-wait body; no changes made")
        return 0
    result = original.replace(STUB, restored, 1)
    if apply:
        path.write_bytes(result)
    print(f"{path.name}: reference fence restored={apply} bytes={len(result)-len(original):+d} "
          f"before={hashlib.sha256(original).hexdigest()} after={hashlib.sha256(result).hexdigest()}")
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changed = sum(repair(p, args.apply) for p in sorted((ROOT / "generated").glob("ppu_recomp_*.cpp")))
    print(f"reference-wait repairs: {changed}")
