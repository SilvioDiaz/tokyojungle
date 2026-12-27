# Tokyo Jungle Recompiled -- full automatic build (called by BUILD.bat).
#
# Needs only, in -Root:
#   * the extracted game folder (any name; it must contain USRDIR\EBOOT.BIN and PARAM.SFO)
#   * the license file UP9000-NPUA80523_00-TOKYOJUNGLE00001.rap
# Produces, in -Root:
#   * TokyoJungle.exe        launcher (resolution / full screen screen)
#   * engine\                recompiled game, ffmpeg.exe, decrypted EBOOT.ELF
#   * launcher.ini           points the launcher at the game folder
# Work files go to -Root\.build (safe to delete after a successful build).
#
# Steps: tools (winget) -> ps3recomp + patches -> decrypt with RPCS3 ->
# generate PPU/SPU code -> compile -> launcher -> assemble.
#
# RecompLauncher (TokyoJungle.exe --prepare) adds -Game <folder> (the game folder,
# anywhere; the .rap may also sit in it or next to it) and -Progress (prints
# "progress <0..1> <text>" lines for its setup screen).
param(
    [Parameter(Mandatory = $true)][string]$Root,
    [string]$Rpcs3 = '',        # existing rpcs3.exe; empty = auto-detect or download
    [switch]$Rebuild,           # regenerate and recompile even if the game is built
    [Alias('Game')][string]$GameFolder = '',  # the extracted game folder; empty = found in -Root
    [switch]$Progress           # print progress lines for RecompLauncher
)
$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path -LiteralPath $Root).ProviderPath
$Repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
$Work = Join-Path $Root '.build'
$Log = Join-Path $Root 'build.log'
$PinnedRecomp = 'd7fff845aca42b5083791801a01d150f5f0ec18c'
# Known releases (TITLE_ID -> decrypted EBOOT.ELF identity). Everything else
# that differs between releases lives in config/regions.json.
$Regions = @{
    'NPUA80523' = @{ Name = 'North America (PSN)'; ElfSha = '6D253F6429485B43B816FD6884611377626EE95DB5DD9200EA58395C93A0812D' }
    'NPHA80203' = @{ Name = 'Asia (PSN)';          ElfSha = '3BD39981EA90E504E29276855C3ABC8A0DBF697BA4D7D3CD49547C70B44236C3' }
    'BCAS20233' = @{ Name = 'Asia (disc)';         ElfSha = '3BD39981EA90E504E29276855C3ABC8A0DBF697BA4D7D3CD49547C70B44236C3' }
}
New-Item -ItemType Directory -Force -Path $Work | Out-Null

$script:At = 0.0
function Say-Progress([double]$at, $text) {
    if (-not $Progress) { return }
    if ($at -ge 0) { $script:At = $at }
    Write-Host ('progress {0} {1}' -f $script:At.ToString('0.###', [Globalization.CultureInfo]::InvariantCulture), $text)
}
function Say($text, [double]$at = -1) {
    Write-Host ''
    Write-Host "==> $text" -ForegroundColor Cyan
    Add-Content -LiteralPath $Log -Value "==> $text"
    Say-Progress $at $text
}
function Fail($text) {
    Write-Host ''
    Write-Host "ERRO: $text" -ForegroundColor Red
    Write-Host "Detalhes em: $Log"
    Add-Content -LiteralPath $Log -Value "ERRO: $text"
    Say-Progress -1 "ERRO: $text"
    exit 1
}
# Run a native command, log everything, stop on failure.
function Run($what, [scriptblock]$cmd) {
    & $cmd *>&1 | ForEach-Object { "$_" } | Add-Content -LiteralPath $Log
    if ($LASTEXITCODE) { Fail "$what (codigo $LASTEXITCODE)" }
}
function Refresh-Path {
    $env:PATH = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Winget-Install($id, $extra) {
    Say "Instalando $id (winget)"
    $wargs = @('install', '-e', '--id', $id, '--silent', '--accept-package-agreements',
              '--accept-source-agreements', '--disable-interactivity') + $extra
    & winget @wargs *>&1 | ForEach-Object { "$_" } | Add-Content -LiteralPath $Log
    Refresh-Path
}
function Find-7Zip {
    foreach ($c in @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe")) {
        if (Test-Path $c) { return $c }
    }
    $cmd = Get-Command 7z.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}
function Find-WingetExe($pattern, $exe) {
    $pkgs = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    Get-ChildItem -Path $pkgs -Directory -Filter $pattern -ErrorAction SilentlyContinue |
        ForEach-Object { Get-ChildItem -Path $_.FullName -Recurse -Filter $exe -ErrorAction SilentlyContinue } |
        Select-Object -First 1 -ExpandProperty FullName
}

"Tokyo Jungle build $(Get-Date -Format s)" | Set-Content -LiteralPath $Log

# --- 0. Inputs ------------------------------------------------------------------
Say 'Procurando a pasta do jogo e o arquivo .rap' 0.01
function Find-GameFolder([string]$path) {
    # Accept either the game folder itself (PARAM.SFO + USRDIR\EBOOT.BIN) or a
    # folder holding PS3_GAME (a disc dump / ISO extraction directory).
    $candidates = @($path, (Join-Path $path 'PS3_GAME'))
    foreach ($c in $candidates) {
        if ((Test-Path -LiteralPath (Join-Path $c 'USRDIR\EBOOT.BIN')) -and
            (Test-Path -LiteralPath (Join-Path $c 'PARAM.SFO'))) {
            return Get-Item -LiteralPath $c
        }
    }
    return $null
}
if ($GameFolder) {
    $game = Find-GameFolder $GameFolder
    if (-not $game) { Fail "a pasta $GameFolder nao tem USRDIR\EBOOT.BIN e PARAM.SFO (nem em PS3_GAME)" }
} else {
    $game = $null
    foreach ($dir in @(Get-ChildItem -LiteralPath $Root -Directory)) {
        $game = Find-GameFolder $dir.FullName
        if ($game) { break }
    }
    if (-not $game) { Fail "nenhuma pasta com USRDIR\EBOOT.BIN e PARAM.SFO em $Root" }
}
$sfoPath = Join-Path $game.FullName 'PARAM.SFO'
$sfo = [IO.File]::ReadAllBytes($sfoPath)
$sfoText = [Text.Encoding]::ASCII.GetString($sfo)
$titleId = $null
foreach ($id in $Regions.Keys) { if ($sfoText.Contains($id)) { $titleId = $id; break } }
if (-not $titleId) {
    Fail "a pasta $($game.Name) nao e uma versao suportada do Tokyo Jungle (TITLE_ID esperado: $($Regions.Keys -join ', '))"
}
$Region = $Regions[$titleId]
$ElfSha = $Region.ElfSha
# The license (.rap): next to BUILD.bat, else in the game folder or next to it.
# NA is a PSN (NPDRM) EBOOT and needs it; the Asian disc EBOOT decrypts without one.
$searchDirs = @($Root, $game.FullName, (Split-Path $game.FullName)) | Select-Object -Unique
$allRaps = @($searchDirs | ForEach-Object {
    Get-ChildItem -LiteralPath $_ -Filter '*.rap' -ErrorAction SilentlyContinue
})
$rap = $allRaps | Where-Object { $name = $_.Name; @($Regions.Keys | Where-Object { $name -like "*$_*" }).Count -gt 0 } |
    Select-Object -First 1
if (-not $rap) { $rap = $allRaps | Select-Object -First 1 }
$needsRap = ($titleId -eq 'NPUA80523')
if (-not $rap -and $needsRap) {
    Fail "falta o arquivo .rap em $Root ou na pasta do jogo (UP9000-NPUA80523_00-TOKYOJUNGLE00001.rap)"
}
Write-Host "    regiao: $titleId ($($Region.Name))"
Write-Host "    jogo: $($game.Name)   licenca: $(if ($rap) { $rap.Name } else { '(nao precisa)' })"

# --- 1. Tools ---------------------------------------------------------------------
Say 'Conferindo ferramentas (Python, CMake, Ninja, LLVM, Visual Studio Build Tools, FFmpeg)' 0.03
Refresh-Path
$py = $null
foreach ($c in @("$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
                 "$env:ProgramFiles\Python311\python.exe")) { if (Test-Path $c) { $py = $c; break } }
if (-not $py) {
    Winget-Install 'Python.Python.3.11' @()
    $py = "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe"
    if (-not (Test-Path $py)) { Fail 'Python 3.11 nao foi instalado' }
}
function Find-Exe([string]$name, [string[]]$paths = @()) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source) { return $cmd.Source }
    foreach ($p in $paths) { if ($p -and (Test-Path -LiteralPath $p)) { return $p } }
    return $null
}
$cmake = Find-Exe 'cmake.exe' @("$env:ProgramFiles\CMake\bin\cmake.exe", "$env:ProgramFiles(x86)\CMake\bin\cmake.exe")
if (-not $cmake) {
    Winget-Install 'Kitware.CMake' @(); Refresh-Path
    $cmake = Find-Exe 'cmake.exe' @("$env:ProgramFiles\CMake\bin\cmake.exe")
}
$clang = Find-Exe 'clang-cl.exe' @("$env:ProgramFiles\LLVM\bin\clang-cl.exe",
                                  "$env:ProgramFiles(x86)\LLVM\bin\clang-cl.exe")
if (-not $clang) {
    Winget-Install 'LLVM.LLVM' @(); Refresh-Path
    $clang = Find-Exe 'clang-cl.exe' @("$env:ProgramFiles\LLVM\bin\clang-cl.exe")
}
$ninja = Find-Exe 'ninja.exe' @((Find-WingetExe 'Ninja-build.Ninja*' 'ninja.exe'))
if (-not $ninja) {
    Winget-Install 'Ninja-build.Ninja' @(); Refresh-Path
    $ninja = Find-Exe 'ninja.exe' @((Find-WingetExe 'Ninja-build.Ninja*' 'ninja.exe'))
}
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = $null
if (Test-Path $vswhere) {
    $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if (-not $vs) {
    Write-Host '    Visual Studio Build Tools: o instalador pode pedir permissao de administrador.'
    Winget-Install 'Microsoft.VisualStudio.2022.BuildTools' @('--override',
        '--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended')
    $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { Fail 'Visual Studio Build Tools (C++) nao foi instalado' }
}
$ffmpeg = Find-Exe 'ffmpeg.exe' @((Find-WingetExe 'Gyan.FFmpeg*' 'ffmpeg.exe'))
if (-not $ffmpeg) {
    Winget-Install 'Gyan.FFmpeg' @(); Refresh-Path
    $ffmpeg = Find-Exe 'ffmpeg.exe' @((Find-WingetExe 'Gyan.FFmpeg*' 'ffmpeg.exe'))
}
foreach ($t in @($cmake, $clang, $ninja, $ffmpeg)) {
    if (-not $t -or -not (Test-Path -LiteralPath $t)) { Fail "ferramenta faltando: $t" }
}
$env:PATH = "$(Split-Path $ninja);$(Split-Path $cmake);$(Split-Path $clang);" +
            "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer;$env:PATH"
# MSVC headers/libs for clang-cl
cmd /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul && set" | ForEach-Object {
    if ($_ -match '^(.*?)=(.*)$') { Set-Item "env:$($matches[1])" $matches[2] }
}
Run 'pip install' { & $py -m pip install -q --disable-pip-version-check -r (Join-Path $Repo 'requirements.txt') }

# --- 2. ps3recomp + patches --------------------------------------------------------
# Stamps record what a build came from, so running BUILD.bat again after
# `git pull` re-patches and recompiles instead of keeping the old game.
# Builds made before the stamps existed have none and are redone once.
function Read-Stamp($path) {
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    $text = Get-Content -LiteralPath $path -Raw
    if (-not $text) { return '' }     # old builds left an empty .tj-patched
    return $text.Trim()
}
$Patches = @('ps3recomp-tokyojungle-2026-10-17.patch', 'tj-build-fixes.patch', 'tj-asia.patch')
$PatchStamp = ($Patches | ForEach-Object {
    (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Repo "patches\ps3recomp\$_")).Hash
}) -join ' '
$Recomp = Join-Path (Split-Path $Repo) 'ps3recomp'
$PatchedMark = Join-Path $Recomp '.tj-patched'
if ((Read-Stamp $PatchedMark) -ne $PatchStamp) {
    if (Test-Path (Join-Path $Recomp '.git')) {
        Say 'Atualizando o ps3recomp com os patches novos' 0.1
        Run 'git checkout' { git -C $Recomp checkout -q -f $PinnedRecomp }
        Run 'git clean' { git -C $Recomp clean -q -fdx }
    } else {
        Say 'Baixando o ps3recomp e aplicando os patches' 0.1
        if (Test-Path $Recomp) { Remove-Item -Recurse -Force $Recomp }
        Run 'git clone ps3recomp' { git clone -q https://github.com/sp00nznet/ps3recomp.git $Recomp }
        Run 'git checkout' { git -C $Recomp checkout -q $PinnedRecomp }
    }
    foreach ($p in $Patches) {
        Run "git apply $p" { git -C $Recomp apply --whitespace=nowarn (Join-Path $Repo "patches\ps3recomp\$p") }
    }
    Set-Content -LiteralPath $PatchedMark -Value $PatchStamp -Encoding ASCII
}

# --- 3. Decrypt (RPCS3) -------------------------------------------------------------
$InDir = Join-Path $Repo 'input'
$Dec = Join-Path $Work 'decrypt'
New-Item -ItemType Directory -Force -Path $InDir, $Dec | Out-Null
$edat = Join-Path $game.FullName 'USRDIR\data\tj.edat'
$edatBackup = "$edat.original"
$hasEdat = Test-Path -LiteralPath $edat
$inElf = Join-Path $InDir 'EBOOT.ELF'
$needElf = -not (Test-Path -LiteralPath $inElf)
if (-not $needElf) {
    $needElf = ((Get-FileHash -Algorithm SHA256 -LiteralPath $inElf).Hash -ne $ElfSha)
}
$needEdat = $hasEdat -and ((Get-Item -LiteralPath $edat).Length -ne 22)   # the decrypted tj.edat is 22 bytes
if ($needElf -or $needEdat) {
    Say 'Descriptografando o jogo com a sua licenca (RPCS3)' 0.15
    if (-not $Rpcs3) {
        foreach ($c in @('C:\Emulator\PS3\rpcs3.exe', "$env:ProgramFiles\RPCS3\rpcs3.exe",
                         (Join-Path $Work 'rpcs3\rpcs3.exe'))) { if (Test-Path $c) { $Rpcs3 = $c; break } }
    }
    if (-not $Rpcs3) {
        Write-Host '    Baixando o RPCS3 portatil (github.com/RPCS3/rpcs3-binaries-win)'
        $rel = curl.exe -sL https://api.github.com/repos/RPCS3/rpcs3-binaries-win/releases/latest | ConvertFrom-Json
        $asset = $rel.assets | Where-Object { $_.name -like '*_win64_msvc.7z' } | Select-Object -First 1
        $hash = $rel.assets | Where-Object { $_.name -like '*_win64_msvc.7z.sha256' } | Select-Object -First 1
        if (-not $asset) { Fail 'nao achei o download do RPCS3' }
        $archive = Join-Path $Work 'rpcs3.7z'
        Run 'download RPCS3' { curl.exe -sL -o $archive $asset.browser_download_url }
        if ($hash) {
            $want = ((curl.exe -sL $hash.browser_download_url) -split '\s+')[0].ToUpper()
            if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $want) { Fail 'download do RPCS3 corrompido (SHA-256)' }
        }
        $dir = Join-Path $Work 'rpcs3'
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        # Windows' own tar opens this .7z only on recent builds; older Windows 10
        # fails with "LZMA codec is unsupported". Then use 7-Zip (installed if missing).
        & tar.exe -xf $archive -C $dir *>&1 | ForEach-Object { "$_" } | Add-Content -LiteralPath $Log
        if ($LASTEXITCODE -or -not (Test-Path (Join-Path $dir 'rpcs3.exe'))) {
            $sevenZip = Find-7Zip
            if (-not $sevenZip) { Winget-Install '7zip.7zip' @(); $sevenZip = Find-7Zip }
            if (-not $sevenZip) { Fail 'nao consegui extrair o RPCS3: instale o 7-Zip (https://7-zip.org) e rode o BUILD.bat de novo' }
            Run 'extrair RPCS3 (7-Zip)' { & $sevenZip x -y "-o$dir" $archive }
        }
        $Rpcs3 = Join-Path $dir 'rpcs3.exe'
    }
    $exdata = Join-Path (Split-Path $Rpcs3) 'dev_hdd0\home\00000001\exdata'
    New-Item -ItemType Directory -Force -Path $exdata | Out-Null
    if ($rap) { Copy-Item -LiteralPath $rap.FullName -Destination $exdata -Force }
    Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $Dec '*')
    Copy-Item -LiteralPath (Join-Path $game.FullName 'USRDIR\EBOOT.BIN') -Destination $Dec
    if ($hasEdat) {
        if (Test-Path -LiteralPath $edatBackup) { Copy-Item -LiteralPath $edatBackup (Join-Path $Dec 'tj.edat') }
        else { Copy-Item -LiteralPath $edat (Join-Path $Dec 'tj.edat') }
    }
    # One file per call: RPCS3 decrypts only the first path it is given.
    $decryptTargets = @('EBOOT.BIN')
    if ($hasEdat) { $decryptTargets += 'tj.edat' }
    foreach ($f in $decryptTargets) {
        Start-Process -FilePath $Rpcs3 -WorkingDirectory (Split-Path $Rpcs3) -Wait -WindowStyle Hidden `
            -ArgumentList @('--headless', '--decrypt', "`"$Dec\$f`"") | Out-Null
    }
    $elf = Join-Path $Dec 'EBOOT.elf'
    if (-not (Test-Path -LiteralPath $elf)) { Fail 'o RPCS3 nao descriptografou o EBOOT (o .rap e deste jogo?)' }
    $elfHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $elf).Hash
    if ($elfHash -ne $ElfSha) {
        $other = $Regions.GetEnumerator() | Where-Object { $_.Value.ElfSha -eq $elfHash } | Select-Object -First 1
        if ($other) {
            Fail "o EBOOT descriptografado e de $($other.Key) ($($other.Value.Name)), mas o PARAM.SFO diz $titleId"
        }
        Fail 'EBOOT descriptografado diferente do esperado (versao do jogo diferente?)'
    }
    Copy-Item $elf $inElf -Force
    if ($hasEdat) {
        $plain = Join-Path $Dec 'tj.edat.unedat'
        if (-not (Test-Path -LiteralPath $plain)) { Fail 'o RPCS3 nao descriptografou o tj.edat' }
        if (-not (Test-Path -LiteralPath $edatBackup)) { Copy-Item -LiteralPath $edat $edatBackup }
        Copy-Item $plain -Destination $edat -Force   # the runtime reads a plain tj.edat directly
    }
}
Copy-Item -LiteralPath (Join-Path $game.FullName 'PARAM.SFO') (Join-Path $InDir 'PARAM.SFO') -Force

# --- 4. Generate code and compile --------------------------------------------------------
$Exe = Join-Path $Repo 'build-clang\tokyojungle.exe'
$BuiltMark = Join-Path $Repo 'build-clang\.tj-built'
$Head = [string](git -C $Repo rev-parse HEAD 2>$null)
$BuildStamp = "$($Head.Trim()) $PatchStamp"
$stale = (Read-Stamp $BuiltMark) -ne $BuildStamp
Push-Location $Repo
if ($Rebuild -or $stale -or -not (Test-Path $Exe)) {
    if ($stale -and (Test-Path $Exe)) { Say 'Codigo novo baixado: o jogo vai ser recompilado' }
    # A failed build must not leave the old exe to be copied as if it were new.
    if (Test-Path $BuiltMark) { Remove-Item -Force $BuiltMark }
    if (Test-Path $Exe) { Remove-Item -Force $Exe }
    Say 'Convertendo o codigo do PS3 (PPU) -- alguns minutos' 0.25
    if (Test-Path 'generated') { Remove-Item -Recurse -Force 'generated' }
    Run 'analyze.py' { & $py scripts\analyze.py }
    Run 'fix_import_slots.py' { & $py scripts\fix_import_slots.py }
    Run 'tj_split_fixups.py' { & $py scripts\tj_split_fixups.py }
    Say 'Convertendo os 18 blocos SPU' 0.35
    Run 'tj_extract_spu_images.py' { & $py scripts\tj_extract_spu_images.py }
    Run 'tj_lift_spu.py' { & $py scripts\tj_lift_spu.py }
    Run 'fuse_spu_loops.py' { & $py -I scripts\fuse_spu_loops.py --apply }
    Say 'Compilando o jogo -- pode levar de 20 a 60 minutos' 0.4
    Run 'cmake configure' { cmake -B build-clang -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl }
    if ($Progress) {
        # Ninja's "[n/total]" lines become progress from 0.4 to 0.95.
        & cmake --build build-clang *>&1 | ForEach-Object {
            $line = "$_"
            if ($line -match '^\[(\d+)/(\d+)\]') {
                $p = [Math]::Round(0.4 + 0.55 * [int]$matches[1] / [int]$matches[2], 2)
                if ($p -gt $script:At) { Say-Progress $p "Compilando o jogo ($($matches[1])/$($matches[2]))" }
            }
            $line
        } | Add-Content -LiteralPath $Log
        if ($LASTEXITCODE) { Fail "cmake build (codigo $LASTEXITCODE)" }
    } else {
        Run 'cmake build' { cmake --build build-clang }
    }
}
if (-not (Test-Path $Exe)) { Fail 'a compilacao nao gerou o tokyojungle.exe' }
Set-Content -LiteralPath $BuiltMark -Value $BuildStamp -Encoding ASCII

Say 'Compilando o launcher' 0.96
$launcherSrc = Join-Path $Repo 'tools\launcher\launcher.c'
$launcherExe = Join-Path $Work 'TokyoJungle.exe'
Run 'launcher' { clang-cl /O2 /nologo /MT /utf-8 -D_CRT_SECURE_NO_WARNINGS $launcherSrc "/Fe:$launcherExe" "/Fo:$Work\launcher.obj" /link /SUBSYSTEM:WINDOWS user32.lib gdi32.lib }
Pop-Location

# --- 5. Assemble ---------------------------------------------------------------------------
Say 'Montando a pasta final' 0.98
$Engine = Join-Path $Root 'engine'
New-Item -ItemType Directory -Force -Path (Join-Path $Engine 'input') | Out-Null
Copy-Item $Exe $Engine -Force
Copy-Item $ffmpeg $Engine -Force
Copy-Item (Join-Path $InDir 'EBOOT.ELF'), (Join-Path $InDir 'PARAM.SFO') (Join-Path $Engine 'input') -Force
if (-not (Test-Path (Join-Path $Engine 'controls.ini'))) { Copy-Item (Join-Path $Repo 'controls.ini') $Engine }
$launcherDest = Join-Path $Root 'TokyoJungle.exe'
try { Copy-Item $launcherExe $launcherDest -Force -ErrorAction Stop }
catch {
    # TokyoJungle.exe --prepare is running this build: a running exe can be renamed, not replaced.
    Move-Item -LiteralPath $launcherDest "$launcherDest.old" -Force
    Copy-Item $launcherExe $launcherDest -Force
}
$ini = Join-Path $Root 'launcher.ini'
if ($GameFolder) {
    # A folder picked anywhere: the launcher reads a full path in game=.
    if (-not (Test-Path $ini)) { "[paths]`r`ngame=$($game.FullName)`r`n" | Set-Content -LiteralPath $ini -Encoding Default }
    else {
        $text = Get-Content -LiteralPath $ini -Raw
        if ($text -notmatch '(?m)^game=') { Add-Content -LiteralPath $ini -Value "`r`n[paths]`r`ngame=$($game.FullName)" -Encoding Default }
        else {
            $text = $text -replace '(?m)^game=[^\r\n]*', ('game=' + $game.FullName.Replace('$', '$$'))
            Set-Content -LiteralPath $ini -Value $text -NoNewline -Encoding Default
        }
    }
} elseif (-not (Test-Path $ini)) { "[paths]`r`ngame=$($game.Name)`r`n" | Set-Content -LiteralPath $ini -Encoding ASCII }
else {
    $text = Get-Content -LiteralPath $ini -Raw
    if ($text -notmatch '(?m)^game=') { Add-Content -LiteralPath $ini -Value "`r`n[paths]`r`ngame=$($game.Name)" }
}

Write-Host ''
Write-Host 'PRONTO! Abra o TokyoJungle.exe para jogar.' -ForegroundColor Green
Write-Host "A pasta $Work pode ser apagada (ocupa espaco; so serve para recompilar)."
Say-Progress 1 'Pronto'
exit 0
