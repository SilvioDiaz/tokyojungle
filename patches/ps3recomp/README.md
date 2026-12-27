# ps3recomp changes used by this port

`ps3recomp-tokyojungle-2026-10-17.patch` holds every runtime change this port
needs, as one patch against
[sp00nznet/ps3recomp](https://github.com/sp00nznet/ps3recomp) commit
`d7fff845aca42b5083791801a01d150f5f0ec18c`.

```bash
git clone https://github.com/sp00nznet/ps3recomp.git
cd ps3recomp
git checkout d7fff845aca42b5083791801a01d150f5f0ec18c
git apply ../tokyojungle/patches/ps3recomp/ps3recomp-tokyojungle-2026-10-17.patch
```

Keep `ps3recomp/` next to `tokyojungle/` (the CMake build looks for it there).

`tj-build-fixes.patch` (applied after `ps3recomp-tokyojungle-2026-10-17.patch` by
`scripts/tj_build_all.ps1`) also carries runtime fixes that do not change game data:

- `cellFsFsync` (HLE) and `sys_fs_fsync` (syscall 820) treat a read-only stream as a
  successful no-op: Windows `_commit()` rejects a read-only descriptor with `EBADF`
  (the title printed `failed to sync file (8001002A)` for files it only read), and the
  syscall layer rejected read-only fds outright.
- `cellMsgDialog` uses the real `CellMsgDialogType` bit layout (button type is bits 4-6,
  mask `0x70`: `0xA1` is an OK dialog, not "no buttons") and keeps dialogs open across
  polls. Button dialogs auto-answer their default button on the next
  `cellSysutilCheckCallback`; dialogs without buttons or with progress bars stay open
  until `cellMsgDialogClose`/`Abort`. `cellMsgDialogClose` returns `CELL_OK` while the
  dialog is open (including while a close/auto-answer is pending) and only
  `DIALOG_NOT_OPENED` once it closed, stopping the title's state machine from retrying
  `Close` forever. `Close` also overrides a pending auto-answer to report
  `CELL_MSGDIALOG_BUTTON_NONE`.
- `cellGameBootCheck` / `cellGameDataCheck` report 64 GB free HDD space instead of 1 GB
  so install size checks do not fail with `cellGameContentErrorDialog(NOSPACE_EXIT)`.
- `ps3_indirect_call` increments `g_indirect_call_count` for the external watchdog's
  indirect-branch rate readout.


Main areas (137 files):

- **RSX → Direct3D 12 renderer** (`libs/video/rsx_d3d12_backend.c`, `cellGcmSys.c`):
  - full geometry/texture/render-target path;
  - prefix replay with GPU ownership and early texture-label publication;
  - 384 texture slots, a 4096-entry vertex-shader cache and an on-disk shader cache;
  - background shader compiling, multi-threaded vertex conversion and a host FXAA present pass;
  - a libgcm-style FIFO ring recycle and an Alt-key menu-loop fix;
  - 60 FPS: the game's own 30/60 flip governor held at 60, display-locked vblank and present pacing;
  - 2K render scale (`TJ_RENDER_SCALE=2`, 2560x1440) with a DPI-aware window;
  - heavy-scene speedups: per-draw vertex decode plan, label-scan memo, deferred texture write-watch proofs
    (one query per distinct texture per FIFO window), GPU-edge no-wait;
  - PC key prompts drawn into the game's button atlases (`PS3RECOMP_PROMPT_ART`).
- **SPURS / SPU** (`libs/spurs`, `runtime/spu`): job chains, job guards, workload dispatch, reusable job contexts and the reservation and main-write gates.
- **System** (`libs/system`, `runtime/syscalls`, `runtime/ppu`):
  - save data, with an in-flight guard so a window close never cuts a save;
  - EDAT (klicensee) reads for the title's own `tj.edat`;
  - fonts, PAMF movies, pad input, and cached hot-path environment lookups;
  - audio: larger shared-mode buffer and MMCSS priority against crackle on alt-tab.
- **Tests**: native unit tests under `libs/video/tests`, `runtime/*/tests` and `tests/`.
