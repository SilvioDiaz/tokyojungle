"""Compile actual title adapter, dialog queue and original error callback."""
from pathlib import Path
import mmap
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT.parent / "ps3recomp"


def elf_vaddr_u32(elf_path, vaddr):
    data = Path(elf_path).read_bytes()
    assert data[:4] == b"\x7fELF"
    phoff = struct.unpack_from(">Q", data, 32)[0]
    entsz, num = struct.unpack_from(">HH", data, 54)
    for i in range(num):
        off = phoff + i * entsz
        p_type, _, p_offset, p_vaddr, _, p_filesz, _, _ = struct.unpack_from(">IIQQQQQQ", data, off)
        if p_type == 1 and p_vaddr <= vaddr < p_vaddr + p_filesz:
            pos = p_offset + (vaddr - p_vaddr)
            return struct.unpack_from(">I", data, pos)[0]
    raise AssertionError(f"vaddr 0x{vaddr:X} not in PT_LOAD")


def function(text, signature):
    start = text.index(signature)
    brace = text.index("{", start)
    end, depth = brace + 1, 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    adapter = function((ROOT / "src/main.cpp").read_text(),
                       "static void tj_cellMsgDialogOpenErrorCode(")
    elf = ROOT / "input/EBOOT.ELF"
    # The OK callback's code address differs between releases (NA 0x15F20C);
    # its OPD in .data at 0x349518 is shared. Default to NA when no ELF is present.
    callback_func = elf_vaddr_u32(elf, 0x349518) if elf.exists() else 0x0015F20C
    with (ROOT / "generated/ppu_recomp_000.cpp").open("rb") as file:
        with mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
            start = mapped.find(("void func_%08X(ppu_context* ctx)" % callback_func).encode())
            assert start >= 0
            end = mapped.find(b"\nvoid func_", start + 20)
            callback = mapped[start:end].decode("latin1")
    prefix = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <windows.h>
#include "ppu_memory.h"
#include "cellMsgDialog.h"
#include "cellSysutil.h"
#include "ps3emu/guest_call.h"
static uint8_t arena[0x30000];
uint8_t* vm_base = arena;
int g_resv_store_active = 0;
void ppu_resv_break_store(uint64_t,uint32_t) { abort(); }
ps3_guest_caller_fn g_ps3_guest_caller = nullptr;
static int passed,failed,calls;
static DWORD dispatch_thread;
#define CHECK(x) do { if(x)++passed;else{++failed;fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#x);} }while(0)
'''
    exercise = r'''
static s32 expect_button=CELL_MSGDIALOG_BUTTON_OK;
static void guest(uint32_t opd,uint64_t a0,uint64_t a1,uint64_t a2,uint64_t a3,
                  uint64_t a4,uint64_t a5,uint64_t a6,uint64_t a7) {
    ++calls;
    CHECK(GetCurrentThreadId()==dispatch_thread);
    CHECK(opd==0x349518&&(int32_t)a0==expect_button&&a1==0x8000);
    CHECK(!(a2|a3|a4|a5|a6|a7));
    if(opd==0x349518&&a1==0x8000) {
        ppu_context c={};c.gpr[3]=a0;c.gpr[4]=a1;
        CALLBACK_FUNC(&c);
    }
}
static int64_t open_error(bool callback=true) {
    ppu_context c={};
    c.gpr[3]=0x80130108;
    c.gpr[4]=callback?0xCAFE000000349518ull:0;
    c.gpr[5]=0xDEADBEEF00008000ull;
    c.gpr[6]=0;
    tj_cellMsgDialogOpenErrorCode(&c);
    return (int64_t)c.gpr[3];
}
static int64_t open_type(uint32_t type) {
    return cellMsgDialogOpen2(type,(const char*)(uintptr_t)0,
        (CellMsgDialogCallback)(uintptr_t)0x349518,
        (void*)(uintptr_t)0x8000,nullptr);
}
int main() {
    dispatch_thread=GetCurrentThreadId();g_ps3_guest_caller=guest;
    arena[0x2808C]=1;

    // The adapter's OK dialog stays open until the next sysutil poll, then
    // answers OK; a second Open2 while it is open is rejected as BUSY.
    CHECK(open_error()==CELL_OK);
    CHECK(calls==0&&arena[0x2808C]==1);
    CHECK(open_error()==(int64_t)(int32_t)CELL_SYSUTIL_ERROR_BUSY);
    cellMsgDialogDispatchPending();
    CHECK(calls==1&&arena[0x2808C]==0);
    cellMsgDialogDispatchPending();CHECK(calls==1);
    CHECK(cellMsgDialogClose(1.0f)==CELL_MSGDIALOG_ERROR_DIALOG_NOT_OPENED);

    // 0xA1 = OK | disable_cancel | se_normal (the title's install prompt):
    // the button field is bits 4-6, so 0xA1 is an OK dialog, not "no buttons".
    expect_button=CELL_MSGDIALOG_BUTTON_OK;
    CHECK(open_type(0xA1)==CELL_OK);
    CHECK(calls==1);
    cellMsgDialogDispatchPending();
    CHECK(calls==2);
    CHECK(cellMsgDialogClose(0.0f)==CELL_MSGDIALOG_ERROR_DIALOG_NOT_OPENED);

    // 0x81 has no buttons: it stays open across polls until Close() is called.
    expect_button=CELL_MSGDIALOG_BUTTON_NONE;
    CHECK(open_type(0x81)==CELL_OK);
    cellMsgDialogDispatchPending();
    CHECK(calls==2);
    CHECK(open_type(0x81)==(int64_t)(int32_t)CELL_SYSUTIL_ERROR_BUSY);
    CHECK(cellMsgDialogClose(0.0f)==CELL_OK);
    CHECK(cellMsgDialogClose(0.0f)==CELL_OK);
    cellMsgDialogDispatchPending();
    CHECK(calls==3);
    CHECK(cellMsgDialogClose(0.0f)==CELL_MSGDIALOG_ERROR_DIALOG_NOT_OPENED);
    CHECK(cellMsgDialogClose(0.0f)==CELL_MSGDIALOG_ERROR_DIALOG_NOT_OPENED);
    cellMsgDialogDispatchPending();CHECK(calls==3);

    // YESNO answers the default cursor: YES unless DEFAULT_CURSOR_NO is set.
    expect_button=CELL_MSGDIALOG_BUTTON_YES;
    CHECK(open_type(CELL_MSGDIALOG_TYPE_BUTTON_TYPE_YESNO)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==4);
    expect_button=CELL_MSGDIALOG_BUTTON_NO;
    CHECK(open_type(CELL_MSGDIALOG_TYPE_BUTTON_TYPE_YESNO|
                    CELL_MSGDIALOG_TYPE_DEFAULT_CURSOR_NO)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==5);

    // A progress dialog waits for Close(); Close(5000 ms) delays the close and
    // a later Close(0) overrides it.
    expect_button=CELL_MSGDIALOG_BUTTON_NONE;
    CHECK(cellMsgDialogOpen2(CELL_MSGDIALOG_TYPE_PROGRESSBAR_SINGLE,
        (const char*)(uintptr_t)0,(CellMsgDialogCallback)(uintptr_t)0x349518,
        (void*)(uintptr_t)0x8000,nullptr)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==5);
    CHECK(cellMsgDialogClose(5000.0f)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==5);
    CHECK(cellMsgDialogClose(0.0f)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==6);
    CHECK(cellMsgDialogClose(0.0f)==CELL_MSGDIALOG_ERROR_DIALOG_NOT_OPENED);

    // Unknown type bits/button values are rejected without opening a dialog.
    CHECK(open_type(0x40u)==(int64_t)(int32_t)CELL_MSGDIALOG_ERROR_PARAM);
    CHECK(open_type(0x10000u)==(int64_t)(int32_t)CELL_MSGDIALOG_ERROR_PARAM);
    expect_button=CELL_MSGDIALOG_BUTTON_OK;
    CHECK(open_error()==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==7);

    // Abort closes a dialog without invoking its callback.
    expect_button=CELL_MSGDIALOG_BUTTON_NONE;
    CHECK(open_type(0x81)==CELL_OK);
    CHECK(cellMsgDialogAbort()==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==7);
    CHECK(open_type(0x81)==CELL_OK);
    CHECK(cellMsgDialogClose(0.0f)==CELL_OK);
    cellMsgDialogDispatchPending();CHECK(calls==8);

    // Queue capacity must reject cleanly and propagate signed BUSY to the
    // guest. With no guest caller installed the closed dialog's callback stays
    // queued, so 31 poll cycles fill the 32-slot ring.
    expect_button=CELL_MSGDIALOG_BUTTON_OK;
    g_ps3_guest_caller=nullptr;
    for(int i=0;i<31;++i) {
        CHECK(open_error()==CELL_OK);
        cellMsgDialogDispatchPending();
    }
    CHECK(open_error()==(int64_t)(int32_t)CELL_SYSUTIL_ERROR_BUSY);
    CHECK(open_error()==(int64_t)(int32_t)CELL_SYSUTIL_ERROR_BUSY);
    CHECK(calls==8);
    g_ps3_guest_caller=guest;
    cellMsgDialogDispatchPending();CHECK(calls==8+31);
    CHECK(open_error()==CELL_OK);
    g_ps3_guest_caller=nullptr;
    cellMsgDialogDispatchPending();CHECK(calls==8+31);
    g_ps3_guest_caller=guest;
    cellMsgDialogDispatchPending();CHECK(calls==9+31);
    printf("RESULT passed=%d failed=%d callbacks=%d\n",passed,failed,calls);
    return failed?1:0;
}
'''
    with tempfile.TemporaryDirectory(prefix="tj-error-dialog-") as directory:
        temp = Path(directory)
        source = temp / "adapter.cpp"
        source.write_text(prefix + callback + adapter + exercise.replace('CALLBACK_FUNC', 'func_%08X' % callback_func))
        compiler = r"C:\Program Files\LLVM\bin\clang-cl.exe"
        includes = [f"/I{RUNTIME/path}" for path in ("include", "runtime/ppu", "libs/system")]
        common = [compiler,"/nologo","/O2","/D_CRT_SECURE_NO_WARNINGS"]+includes
        commands = [common+["/TC","/c",str(RUNTIME/"libs/system/cellMsgDialog.c"),f"/Fo{temp/'dialog.obj'}"],
                    common+["/std:c++17","/EHsc","/c",str(source),f"/Fo{temp/'adapter.obj'}"],
                    [compiler,"/nologo",str(temp/"adapter.obj"),str(temp/"dialog.obj"),
                     f"/Fe{temp/'adapter.exe'}"]]
        for command in commands:
            build = subprocess.run(command,capture_output=True,text=True)
            if build.returncode:
                print(build.stdout+build.stderr);return build.returncode
        run = subprocess.run([str(temp/"adapter.exe")],capture_output=True,text=True)
        print(next(line for line in run.stdout.splitlines() if line.startswith("RESULT")))
        if run.returncode: print(run.stderr[:800])
        return run.returncode


if __name__ == "__main__":
    raise SystemExit(main())
