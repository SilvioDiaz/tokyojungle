# Game files this port was built and tested with

A version string (`APP_VER 01.00`) is not an identity, so here are the hashes. SHA-256 is the one to check.

## Source disc

The game came from the Redump dump of **Best of PlayStation Network Vol. 1 (USA)**. No ISO was used directly:
the copy used was a PS3 game folder made from that ISO with PS3 Disc Dumper. Redump publishes CRC, MD5 and
SHA-1 for the ISO, not SHA-256:

| Redump ISO | Value |
|---|---|
| Name | `Best of PlayStation Network Vol. 1 (USA).iso` |
| CRC32 | `b30adaa1` |
| MD5 | `fff76b4b34a67166c84297a34cfaa289` |
| SHA-1 | `fdf804def4770be721e737c5cdf501ea3a9186a0` |

Tokyo Jungle is the package in `PS3_EXTRA/D002` of that disc. PARAM.SFO: `TITLE_ID NPUA80523`,
`APP_VER 01.00`, `VERSION 01.00`, `PS3_SYSTEM_VER 03.7000`. No game update applied.

## Files

| File | Bytes | SHA-256 |
|---|---:|---|
| `PS3_EXTRA/D002/DATA000.PKG` (the Tokyo Jungle package) | 2,577,268,768 | `f3b75c548079f75165e7a43f6478d0cc7f86502b782728c38b2cc1975b9ae07c` |
| `USRDIR/EBOOT.BIN` (encrypted) | 3,879,392 | `a37e53c916d1320e0ef7c74dab5d83ca8828bab4c20d5c2fc131b256220172fd` |
| `EBOOT.ELF` (decrypted; the binary that was recompiled) | 3,876,648 | `6d253f6429485b43b816fd6884611377626ee95db5dd9200ea58395c93a0812d` |
| `PARAM.SFO` | 1,040 | `ef125c5e6f49b51f9f33ca9a7050c4ff9622e6d90e8132da9c45b4ffe56af97b` |

More hashes for the same files (SHA-1 / MD5 / CRC32):

| File | SHA-1 | MD5 | CRC32 |
|---|---|---|---|
| `DATA000.PKG` | `6254ff1db5d6948dbde19303cc26799ad0e08a29` | `e23c699f9a624377d578521132a1208a` | `5FD5E02C` |
| `EBOOT.BIN` | `8d4639de5a177796aba0440f3c1ec30a3be675f1` | `904605afc0853849a31d3c395709812b` | `5187DEC6` |
| `EBOOT.ELF` | `78bdfaecc1c27f831ef990e1b6e10dfb8bf978d7` | `69e7337fc2b006a5b9c2f20395ab034c` | `4164D2B1` |
| `PARAM.SFO` | `37a5ec2980dce48aef5930396044ff5966c120e1` | `5ea5a8ce0ab35de1e71556f2509477c7` | `24535EC8` |

## Whole game folder

[GAME_INPUT_usa-extracted.sha256](GAME_INPUT_usa-extracted.sha256) lists the SHA-256 of all 1,118 files in
the extracted game folder (the one passed as `-GameData`). Check your copy from inside that folder:

```bash
sha256sum -c path/to/docs/GAME_INPUT_usa-extracted.sha256
```

The list file itself has SHA-256 `5da0aa53192ffa401593385ab8bcc415d6215c384fe659b65934ade811fa256f`.

## Asian release (`NPHA80203` PSN / `BCAS20233` disc)

The Asian release's `EBOOT.BIN` is a disc SELF (key type 0x19, no NPDRM), so RPCS3 decrypts
it without a `.rap`. Its embedded save prefix is `BCAS20233-AUTO-` and it ships `lang/CH`,
`lang/KO` and `region/ASIA` data (947 files, no `tj.edat`). Title metadata:
`NPHA80203` (`APP_VER 01.00`, PSN data folder) / `BCAS20233` (`APP_VER 01.00`, disc).

| File | Bytes | SHA-256 |
|---|---:|---|
| `PS3_GAME/USRDIR/EBOOT.BIN` (encrypted, `BCAS20233`) | 3,878,904 | `c7624ac80a1f9301c951f637bb95e87aac69e9c523003428b656607269e591d9` |
| `EBOOT.ELF` (decrypted; the binary that is recompiled) | 3,876,472 | `3bd39981ea90e504e29276855c3abc8a0dbf697ba4d7d3cd49547c70b44236c3` |
| `PS3_GAME/PARAM.SFO` (`BCAS20233`, `APP_VER 01.00`) | 1,040 | `fd2ff36d89a369c93f9060e2d4eae045085942131fc0097427f9b0be3c1ae8a6` |
| `dev_hdd0/game/NPHA80203/PARAM.SFO` (PSN data folder) | 269 | `639aaf66f321a84ce3307720de7b5ee03be06f0c8a4ca2e92a0c2c248c819016` |

The 18 embedded SPU programs are byte-identical to the NA release and simply sit `0x580` bytes
earlier in the file; `config/regions.json` records their offsets per region.

### Asian ISO images checked

Two Asian disc images were compared file by file. Both are **`BCAS20233`, `APP_VER 01.00`** with
the same `EBOOT.BIN` (`c7624ac8…`) and the same game data: of the 948 files they share, 947 have
identical SHA-256 (the 7 files renamed `-` → `_` below are byte-identical too); only `PARAM.SFO`
differs. The rest is packaging:

| Image | Bytes | SHA-256 | `PS3_GAME/PARAM.SFO` | Notes |
|---|---:|---|---|---|
| `NPHA80203.iso` | 2,088,239,104 | `cd56c3b24cdd9b8c30c71b2f468fa02b24a54282732e7230fd641ca2e3f4ece4` | `fd2ff36d…` (Chinese title `港版-东京丛林[动作类]`, `ATTRIBUTE 0x25`, system ver `03.5500`) | also holds `PARAM.SFO.BCAS20233` (English title) and a third-party repack `[TOKYO JUNGLE][BCAS20233]ZZZCVC.TAOBAO.COM.PKG` (16,464,224 bytes); USRDIR uses `-` in `EO_ERC-0031_PAC.PAD`, `EO_G-RETRIEVER1_PAC.PAD`, `SND/B-TONE.SGD`, … |
| `Tokyo Jungle (Asia) (Zh,Ko).iso` | 2,342,518,784 | `111b0fa64431d944f4fd02c7983f666a9adb8d2d01f66d5d0e5803997e13f3d2` | `91fd535a…` (English title, `ATTRIBUTE 0x00`, system ver `04.1100`) | adds `PS3_UPDATE/PS3UPDAT.PUP`; the same USRDIR files use `_` (`EO_ERC_0031_PAC.PAD`, `SND/B_TONE.SGD`, …) |

Either image yields the same decrypted `EBOOT.ELF` (`3bd39981…`) and the same `data/lang/CH`,
`data/lang/KO`, `data/region/ASIA` content. The copy used in this repository's `input/` came from
`NPHA80203.iso` (`input/PARAM.SFO` = `fd2ff36d…`).
