"""sys_fs_fsync: a read-only fd succeeds instead of failing with CELL_EBADF.

The syscall-level filesystem layer had the same read-only problem as the
cellFs HLE handler: it rejected read-only fds (accmode == O_RDONLY) with
CELL_EBADF before any flush, and Windows _commit() rejects a read-only
descriptor anyway. The PS3 (like POSIX) accepts fsync on a read-only file.
Writable fds must still flush, commit and report real errors.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_fifo_present_boundary import function

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT.parent / "ps3recomp"


def main():
    text = (RUNTIME / "runtime/syscalls/sys_fs.c").read_text(encoding="utf-8")
    body = function(text, "int64_t sys_fs_fsync(ppu_context* ctx)")

    harness = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cerrno>
struct ppu_context { uint64_t gpr[32]; };
#define LV2_ARG_S32(ctx, n) ((int32_t)(ctx)->gpr[3 + (n)])
#define SYS_FS_FD_MAX 64
#define CELL_OK 0
#define CELL_EBADF ((int64_t)(int32_t)0x8001002A)
#define CELL_EIO ((int64_t)(int32_t)0x8001002B)
#define CELL_FS_O_RDONLY 0x000000
#define CELL_FS_O_WRONLY 0x000001
#define CELL_FS_O_RDWR   0x000002
#define CELL_FS_O_ACCMODE 0x000003
typedef struct sys_fs_fd_info {
    int    active;
    FILE*  fp;
    char   path[512];
    int    flags;
} sys_fs_fd_info;
static sys_fs_fd_info g_sys_fs_fds[SYS_FS_FD_MAX];
static int64_t sys_fs_host_error(int err) {
    return err == EBADF ? (int64_t)(int32_t)CELL_EBADF : (int64_t)(int32_t)CELL_EIO;
}
static unsigned checks, failures, flushes, commits;
static int commit_rc;
static int fake_fflush(FILE*) { ++flushes; return 0; }
static int fake_commit(int) {
    ++commits;
    if (commit_rc) { errno = EBADF; return -1; }
    return 0;
}
#ifdef _WIN32
#define _commit fake_commit
#define _fileno(x) 3
#define fflush fake_fflush
#else
#define fsync fake_commit
#define fileno(x) 3
#define fflush fake_fflush
#endif
FUNCTIONS
static int64_t run(int fd) {
    ppu_context c;
    memset(&c, 0, sizeof c);
    c.gpr[3] = (uint64_t)(int64_t)fd;
    return sys_fs_fsync(&c);
}
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); } } while (0)
int main() {
    static char dummy;
    flushes = commits = 0; commit_rc = 0;
    CHECK(run(2) == CELL_EBADF);                                  /* below fd 3 */
    CHECK(run(3) == CELL_EBADF);                                  /* inactive slot */
    CHECK(run(1000) == CELL_EBADF);                               /* out of range */

    g_sys_fs_fds[0].active = 1; g_sys_fs_fds[0].fp = (FILE*)&dummy;
    g_sys_fs_fds[0].flags = CELL_FS_O_RDONLY;
    CHECK(run(3) == CELL_OK && flushes == 0 && commits == 0);     /* read-only: no-op */

    g_sys_fs_fds[0].flags = CELL_FS_O_RDWR;
    CHECK(run(3) == CELL_OK && flushes == 1 && commits == 1);     /* writable: flush+commit */

    commit_rc = 1;                                                /* real error surfaces */
    CHECK(run(3) == (int64_t)(int32_t)CELL_EBADF);
    g_sys_fs_fds[0].active = 0; g_sys_fs_fds[0].fp = nullptr;
    printf("sys_fs_fsync read-only/writable: %u checks, %u failures\n", checks, failures);
    return failures ? 1 : 0;
}
'''.replace("FUNCTIONS", body)
    compiler = shutil.which("clang++") or r"C:\Program Files\LLVM\bin\clang++.exe"
    with tempfile.TemporaryDirectory(prefix="tj-sys-fs-fsync-") as temp:
        cpp, exe = Path(temp) / "fsync.cpp", Path(temp) / "fsync.exe"
        cpp.write_text(harness, encoding="utf-8")
        subprocess.run([compiler, "-std=c++17", "-O2", "-D_CRT_SECURE_NO_WARNINGS",
                        str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
