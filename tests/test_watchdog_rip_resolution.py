"""Watchdog RIP resolution: a host RIP in ntdll must not become guest func_0025F324."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from test_fifo_present_boundary import function

ROOT = Path(__file__).resolve().parents[1]


def main():
    glue = (ROOT / "src/dispatch_glue.cpp").read_text(encoding="utf-8")
    # The watchdog must resolve through the module-bounded helper and count a
    # stuck streak only for resolved guest functions.
    assert "uint32_t guest = tj_resolve_host_rip((uintptr_t)hc.Rip, &off);" in glue
    assert "stuck_count = tj_watchdog_stuck_step(stuck_count, guest, last_guest);" in glue

    source = r'''
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef void (*recomp_func_t)(void*);
struct func_entry { uint64_t addr; void (*func)(void*); const char* name; };
static volatile int sink;
static void dummy_a(void*) { sink = 1; }
static void dummy_b(void*) { sink = 2; }
static const func_entry function_table[] = {
    { 0x00100000u, dummy_a, "func_00100000" },
    { 0x00200000u, dummy_b, "func_00200000" },
};
static const uint64_t function_table_count = 2;

static unsigned checks, failures;
static void check(bool ok, const char* what) {
    ++checks;
    if (!ok && ++failures <= 8) fprintf(stderr, "FAIL: %s\n", what);
}
''' + function(glue, "static uint32_t tj_resolve_rip(") + "\n" \
   + function(glue, 'extern "C" uint32_t tj_resolve_host_rip(') + "\n" \
   + function(glue, "static const char* tj_watchdog_rip_module(") + "\n" \
   + function(glue, "static int tj_watchdog_stuck_step(") + r'''

int main() {
    uintptr_t host_a = (uintptr_t)&dummy_a;
    uintptr_t host_b = (uintptr_t)&dummy_b;
    uintptr_t lo_host = host_a, hi_host = host_b;
    uint32_t hi_guest = 0x00200000u;
    if (host_a > host_b) { lo_host = host_b; hi_host = host_a; hi_guest = 0x00100000u; }
    (void)lo_host;

    /* A RIP inside a generated body still resolves to its table entry. */
    uintptr_t off = ~(uintptr_t)0;
    uint32_t guest = tj_resolve_host_rip(hi_host + 0x18, &off);
    check(guest == hi_guest && off == 0x18,
          "generated body resolves to its function entry plus offset");

    /* Regression: ntdll sits above every generated body, so the raw resolver
     * maps a DLL RIP to the last table entry with a giant offset. */
    HMODULE ntdll = GetModuleHandleA("ntdll.dll");
    check(ntdll != NULL, "ntdll is loaded");
    void* dll_rip = (void*)GetProcAddress(ntdll, "NtClose");
    check(dll_rip != NULL, "NtClose is exported");
    off = ~(uintptr_t)0;
    uint32_t raw = tj_resolve_rip((uintptr_t)dll_rip, &off);
    check(raw == hi_guest && off > 0x10000u,
          "raw resolver misattributes a DLL RIP to the last generated function");

    /* The module-bounded resolver rejects it instead. */
    off = 777;
    guest = tj_resolve_host_rip((uintptr_t)dll_rip, &off);
    check(guest == 0 && off == 0, "host resolver rejects a RIP in ntdll");

    char name[260] = {};
    uintptr_t module_off = 0;
    const char* module = tj_watchdog_rip_module((uintptr_t)dll_rip, name,
                                                sizeof(name), &module_off);
    check(_stricmp(module, "ntdll.dll") == 0, "host module name is ntdll.dll");
    check(module_off == (uintptr_t)dll_rip - (uintptr_t)ntdll,
          "host module offset is relative to the DLL base");

    /* A run of host samples never becomes [STUCK]; only a single resolved
     * guest function sampled repeatedly does. */
    check(tj_watchdog_stuck_step(0, hi_guest, hi_guest) == 1,
          "same guest function builds a streak");
    check(tj_watchdog_stuck_step(1, hi_guest, hi_guest) == 2,
          "third consecutive sample reaches the STUCK threshold");
    check(tj_watchdog_stuck_step(2, 0, hi_guest) == 0,
          "a host RIP breaks the streak");
    check(tj_watchdog_stuck_step(0, 0, 0) == 0,
          "unresolved samples never accumulate");
    check(tj_watchdog_stuck_step(2, 0x00100000u, hi_guest) == 0,
          "changing guest functions resets the streak");

    printf("%s: %u watchdog RIP checks, %u failures\n",
           failures ? "FAIL" : "PASS", checks, failures);
    return failures ? 1 : 0;
}
'''
    compiler = shutil.which("clang++") or r"C:\Program Files\LLVM\bin\clang++.exe"
    with tempfile.TemporaryDirectory(prefix="tj-watchdog-rip-") as tmp:
        cpp, exe = Path(tmp) / "watchdog_rip.cpp", Path(tmp) / "watchdog_rip.exe"
        cpp.write_text(source, encoding="utf-8")
        subprocess.run([compiler, "-std=c++17", "-O2", str(cpp), "-o", str(exe)],
                       check=True)
        result = subprocess.run([str(exe)])
        sys.exit(result.returncode)


if __name__ == "__main__":
    main()
