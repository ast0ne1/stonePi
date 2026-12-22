# Build tankhost with MinGW gcc (Windows) or gcc (when invoked from WSL/Git).
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$build = Join-Path $here "build"
New-Item -ItemType Directory -Force -Path (Join-Path $build "common\llm") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $build "sim") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $build "fw") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $build "host") | Out-Null

$cc = if (Get-Command gcc -ErrorAction SilentlyContinue) { "gcc" } else { throw "gcc not on PATH" }
$cflags = @(
    "-DTANK_CARTHING", "-DTOUCH_PORT_HOST", "-O2", "-std=c11",
    "-I$root\sim\touchhost", "-I$root\fw", "-I$root\sim", "-I$root\common", "-I$root\common\llm",
    "-Wall", "-Wextra", "-Wno-unused-parameter", "-Wno-sign-compare"
)
$common = @(
    "tank.c","update.c","wifi_nets.c","advanced.c","shelf.c","boot_show.c","advisor.c","render.c",
    "backgrounds.c","icons.c","icons4.c","progression.c","setup.c","audio.c","notice.c","sounds.c",
    "battery.c","passport.c","link.c","tank_link.c","collection.c","gift.c","sdgift.c",
    "vicons.c","swap.c","lib_thumbs.c","school.c","piranha_spike.c","jelly.c","lib_pics.c",
    "octopus.c","octo.c","xt_notice.c"
)
$llm = @("q4_model.c","word_tok.c","advisor_core.c")
$sim = @("advisor_llm.c","persist_port_sim.c","net_port_sim.c","pt_inflate.c")

$objs = @()
foreach ($f in $common) {
    $src = Join-Path $root "common\$f"
    $obj = Join-Path $build ("common\" + ($f -replace '\.c$','.o'))
    if (-not (Test-Path $obj) -or (Get-Item $src).LastWriteTime -gt (Get-Item $obj).LastWriteTime) {
        Write-Host "cc $f"
        & $cc @cflags -c $src -o $obj
        if ($LASTEXITCODE -ne 0) { throw "compile failed: $f" }
    }
    $objs += $obj
}
foreach ($f in $llm) {
    $src = Join-Path $root "common\llm\$f"
    $obj = Join-Path $build ("common\llm\" + ($f -replace '\.c$','.o'))
    if (-not (Test-Path $obj) -or (Get-Item $src).LastWriteTime -gt (Get-Item $obj).LastWriteTime) {
        Write-Host "cc $f"
        & $cc @cflags -O3 -c $src -o $obj
        if ($LASTEXITCODE -ne 0) { throw "compile failed: $f" }
    }
    $objs += $obj
}
foreach ($f in $sim) {
    $src = Join-Path $root "sim\$f"
    $obj = Join-Path $build ("sim\" + ($f -replace '\.c$','.o'))
    if (-not (Test-Path $obj) -or (Get-Item $src).LastWriteTime -gt (Get-Item $obj).LastWriteTime) {
        Write-Host "cc $f"
        & $cc @cflags -c $src -o $obj
        if ($LASTEXITCODE -ne 0) { throw "compile failed: $f" }
    }
    $objs += $obj
}
$obj = Join-Path $build "fw\touch_port_ft3168.o"
Write-Host "cc touch_port_ft3168.c"
& $cc @cflags -c (Join-Path $root "fw\touch_port_ft3168.c") -o $obj
if ($LASTEXITCODE -ne 0) { throw "compile failed: touch_port_ft3168.c" }
$objs += $obj
foreach ($f in @("host_board.c","tankhost.c")) {
    $obj = Join-Path $build ("host\" + ($f -replace '\.c$','.o'))
    Write-Host "cc $f"
    & $cc @cflags -c (Join-Path $here $f) -o $obj
    if ($LASTEXITCODE -ne 0) { throw "compile failed: $f" }
    $objs += $obj
}

$out = Join-Path $here "tankhost.exe"
& $cc -o $out @objs -lm -pthread -lws2_32
if ($LASTEXITCODE -ne 0) { throw "link failed" }
Write-Host "built $out"
