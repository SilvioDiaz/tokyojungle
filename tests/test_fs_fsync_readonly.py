"""cellFsFsync: read-only streams succeed, writable streams flush and commit.

The title fsyncs every file it read before closing it. Windows _commit()
rejects a read-only descriptor with EBADF, which made the title log
"failed to sync file (8001002A)" on each read; the PS3 (like POSIX) accepts
fsync on a read-only file. The handler must keep reporting real write errors.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_fifo_present_boundary import function

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT.parent / "ps3recomp"


def main():
    source_text = (RUNTIME / "runtime/ppu/ppu_fs.cpp").read_text(encoding="utf-8")
    fsync_fn = function(source_text, "static void cellFsFsync(ppu_context* ctx)")
    # cellFsOpen records the access mode, cellFsClose and cellFsSdataOpen clear it.
    assert "g_fd_writable[fd] = (acc != CELL_FS_O_RDONLY) ? 1 : 0;" in source_text
    open_fn = function(source_text, "static void cellFsOpen(ppu_context* ctx)")
    close_fn = function(source_text, "static void cellFsClose(ppu_context* ctx)")
    assert "g_fd_writable[fd]" in open_fn and "g_fd_writable[fd] = 0;" in close_fn

    harness = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cerrno>
struct ppu_context { uint64_t gpr[32]; };
#define FS_MAX 256
static FILE* g_files[FS_MAX];
static uint8_t g_fd_writable[FS_MAX];
static unsigned checks, failures, flushes, commits;
static int commit_rc;
#define CELL_OK 0
#define CELL_EBADF 0x8001002A
#define CELL_EIO 0x8001002B
static uint64_t fs_error(uint32_t e) { return (uint64_t)(int64_t)(int32_t)e; }
static uint64_t fs_errno_error(int err) {
    return err == EBADF ? fs_error(CELL_EBADF) : fs_error(CELL_EIO);
}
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
static uint64_t run(int fd) {
    ppu_context c;
    memset(&c, 0, sizeof c);
    c.gpr[3] = (uint64_t)fd;
    cellFsFsync(&c);
    return c.gpr[3];
}
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); } } while (0)
int main() {
    static char dummy;
    flushes = commits = 0; commit_rc = 0;
    CHECK(run(3) == fs_error(CELL_EBADF));                       /* unopened fd */
    CHECK(run(999) == fs_error(CELL_EBADF));                     /* out of range */
    g_files[3] = (FILE*)&dummy;                                  /* read-only stream */
    g_fd_writable[3] = 0;
    CHECK(run(3) == CELL_OK && flushes == 0 && commits == 0);
    g_fd_writable[3] = 1;                                        /* writable stream */
    flushes = commits = 0;
    CHECK(run(3) == CELL_OK && flushes == 1 && commits == 1);
    commit_rc = 1;                                               /* real error surfaces */
    CHECK(run(3) == fs_error(CELL_EBADF));
    g_files[3] = nullptr;
    g_fd_writable[3] = 0;
    printf("cellFsFsync read-only/writable: %u checks, %u failures\n", checks, failures);
    return failures ? 1 : 0;
}
'''.replace("FUNCTIONS", fsync_fn)
    compiler = shutil.which("clang++") or r"C:\Program Files\LLVM\bin\clang++.exe"
    with tempfile.TemporaryDirectory(prefix="tj-fs-fsync-") as temp:
        cpp, exe = Path(temp) / "fsync.cpp", Path(temp) / "fsync.exe"
        cpp.write_text(harness, encoding="utf-8")
        subprocess.run([compiler, "-std=c++17", "-O2", "-D_CRT_SECURE_NO_WARNINGS",
                        str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
