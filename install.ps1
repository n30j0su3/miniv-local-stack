# MiniV Local Stack — one-command installer for Windows (PowerShell 5.1+).
#
#   powershell -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.ps1 | iex"
#   powershell -ExecutionPolicy Bypass -File install.ps1 -ModelsDir C:\models -NoStart
#
# Builds the TurboQuant fork + MiniV patch series (default: hardware detection picks Vulkan on GPUs with a Vulkan
# driver, CUDA on NVIDIA with the CUDA toolkit, CPU otherwise; override with -Backend vulkan|cuda|cpu), needs
# CMake + git (Vulkan: Vulkan SDK; CUDA: CUDA toolkit; + MSVC Build Tools), installs router presets / ops scripts /
# docs under %LOCALAPPDATA%\miniv-stack and registers a logon task that runs the router on http://127.0.0.1:9161.
# Lanes/custody (systemd --user) are Linux-only. Windows builds are NOT verified by us yet (Linux x86_64 is).
[CmdletBinding()]
param(
  [string]$Prefix    = Join-Path $env:LOCALAPPDATA 'miniv-stack',
  [string]$ModelsDir = Join-Path $env:USERPROFILE 'models\gguf',
  [ValidateSet('auto','vulkan','cuda','cpu')][string]$Backend = 'auto',
  [switch]$NoBuild,
  [switch]$NoStart,
  [switch]$NoTask,
  [int]$Jobs = 0,
  [string]$CmakeArgs = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$ForkUrl = 'https://github.com/TheTom/llama-cpp-turboquant.git'
$ForkRef = 'fca3093c9e6544476bbb2a139a25e17dd63627e1'
$RouterUrl = 'http://127.0.0.1:9161'

function Say($m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Info($m) { Write-Host "    $m" }
function Die($m) { Write-Host "[err ] $m" -ForegroundColor Red; exit 1 }

# --- locate the repository (script directory, or clone when piped) ---
if ($MyInvocation.MyCommand.Path) { $RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path }
else { $RepoDir = $null }
if (-not $RepoDir -or -not (Test-Path (Join-Path $RepoDir 'engine\patches'))) {
  $tmp = Join-Path ([IO.Path]::GetTempPath()) ("miniv-stack." + [guid]::NewGuid().ToString('N').Substring(0, 8))
  Say "Cloning repository into $tmp"
  git clone --depth 1 https://github.com/n30j0su3/miniv-local-stack.git $tmp | Out-Null
  $RepoDir = $tmp
}

# --- hardware detection -> backend recommendation (read-only; mirrors scripts/detect_hardware.py) ---
$Detect = @()
try { $Detect = @(Get-CimInstance Win32_VideoController -ErrorAction Stop | Select-Object Name, @{n='VRAM_MB';e={[math]::Round($_.AdapterRAM / 1MB)}}) } catch { }
$HasNvidia = ($Detect | Where-Object { $_.Name -match 'NVIDIA' }).Count -gt 0 -or [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
$HasAmd    = ($Detect | Where-Object { $_.Name -match 'AMD|Radeon' }).Count -gt 0
$HasNvcc   = [bool](Get-Command nvcc -ErrorAction SilentlyContinue) -or (Test-Path 'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA')
if ($Backend -eq 'auto') {
  Say 'Hardware detection (read-only)'
  foreach ($g in $Detect) { Info ("gpu={0} vram_mb={1}" -f $g.Name, $g.VRAM_MB) }
  if (-not $Detect) { Info 'gpu=none detected (WMI unavailable or no adapter listed)' }
  Info ("cuda_nvcc={0}" -f $(if ($HasNvcc) { 'yes' } else { 'no' }))
  if ($HasNvidia -and $HasNvcc) { $Backend = 'cuda' }
  elseif ($HasNvidia -or $HasAmd) { $Backend = 'vulkan' }   # needs a Vulkan 1.3+ driver (NVIDIA/AMD Adrenalin); unmeasured by us
  else { $Backend = 'cpu' }
  Info ("recommended backend: {0} (auto-selected; override with -Backend vulkan|cuda|cpu)" -f $Backend)
}

Say "Plan"
Info "prefix=$Prefix"
Info "models_dir=$ModelsDir"
Info "backend=$Backend"
Info "engine=$(if ($NoBuild) { 'reuse existing build' } else { "clone $ForkUrl @ $ForkRef + MiniV patches + build ($Backend, x64)" })"
Info "start=$(if ($NoStart) { 'no' } else { 'register logon task and wait for /health' })"

foreach ($tool in 'git') { if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Die "$tool is required (https://git-scm.com/download/win)" } }
if (-not $NoBuild) {
  if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    $cm = Get-ChildItem "$env:ProgramFiles\CMake\bin\cmake.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cm) { $env:Path = "$(Split-Path $cm.FullName);$env:Path" } else { Die 'cmake is required (https://cmake.org/download/)' }
  }
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  if (-not (Test-Path $vswhere)) { Info 'NOTE: Visual Studio Installer not found; cmake will try any available C++ toolchain' }
  if ($Backend -eq 'vulkan' -and -not $env:VULKAN_SDK) {
    $sdk = Get-ChildItem 'C:\VulkanSDK' -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if ($sdk) { $env:VULKAN_SDK = $sdk.FullName } else { Die 'Vulkan SDK not found. Install it (https://vulkan.lunarg.com/sdk/home) or set VULKAN_SDK; a Vulkan 1.3+ GPU driver is required.' }
  }
  if ($Backend -eq 'cuda' -and -not $HasNvcc) { Die 'CUDA backend needs the CUDA toolkit (nvcc). Install it (https://developer.nvidia.com/cuda-downloads) or use -Backend vulkan|cpu.' }
  if ($env:VULKAN_SDK) { Info "VULKAN_SDK=$env:VULKAN_SDK" }
}
if ($Jobs -le 0) { $Jobs = [Environment]::ProcessorCount }

# --- engine ---
$EngineSrc = Join-Path $Prefix 'engine\src'
$BuildDir = "build-$Backend"
if (-not $NoBuild) {
  Say "Engine: TurboQuant fork + MiniV patch series"
  New-Item -ItemType Directory -Force -Path (Split-Path $EngineSrc) | Out-Null
  if (-not (Test-Path (Join-Path $EngineSrc '.git'))) { git clone $ForkUrl $EngineSrc | Out-Null }
  Push-Location $EngineSrc
  try {
    git checkout -q --detach $ForkRef 2>$null
    if ($LASTEXITCODE -ne 0) { git fetch -q origin; git checkout -q --detach $ForkRef }
    if (-not (Test-Path '.miniv-series-applied')) {
      if (-not (git config user.name))  { git config user.name  'MiniV Local Stack installer' }
      if (-not (git config user.email)) { git config user.email 'installer@localhost' }
      $patches = Get-ChildItem (Join-Path $RepoDir 'engine\patches\*.patch') | Sort-Object Name
      Info "applying $($patches.Count) patches"
      git am -q $patches.FullName
      if ($LASTEXITCODE -ne 0) { Die 'git am failed' }
      New-Item -ItemType File -Path '.miniv-series-applied' | Out-Null
    }
  } finally { Pop-Location }
  Say "Building $Backend x64 into $EngineSrc\$BuildDir (log: $Prefix\engine\build.log)"
  $logDir = Join-Path $Prefix 'engine'; New-Item -ItemType Directory -Force -Path $logDir | Out-Null
  Push-Location $EngineSrc
  try {
    $common = '-DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=ON -DLLAMA_USE_PREBUILT_UI=ON -DGGML_NATIVE=ON'
    switch ($Backend) {
      'vulkan' { $common += ' -DGGML_VULKAN=ON -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF' }
      'cuda'   { $common += ' -DGGML_CUDA=ON -DGGML_VULKAN=OFF' }
      'cpu'    { $common += ' -DGGML_VULKAN=OFF' }
    }
    $cfg = "cmake -S . -B $BuildDir -A x64 $common $CmakeArgs"
    Info $cfg
    cmd /c "$cfg 2>&1" | Tee-Object -FilePath (Join-Path $logDir 'build.log')
    if ($LASTEXITCODE -ne 0) { Die "cmake configure failed (see $logDir\build.log)" }
    cmd /c "cmake --build $BuildDir --config Release -j $Jobs 2>&1" | Tee-Object -FilePath (Join-Path $logDir 'build.log') -Append | Out-Null
    if ($LASTEXITCODE -ne 0) { Die "build failed (see $logDir\build.log)" }
  } finally { Pop-Location }
}
$Exe = Join-Path $EngineSrc "$BuildDir\bin\Release\llama-server.exe"
if (-not (Test-Path $Exe)) { $Exe = Join-Path $EngineSrc "$BuildDir\bin\llama-server.exe" }
if (-not (Test-Path $Exe)) { Die "llama-server.exe not found under $EngineSrc\$BuildDir (run without -NoBuild)" }
Info ((& $Exe --version 2>$null) | Select-Object -First 1)

# --- files (render path tokens) ---
Say "Installing files into $Prefix"
function Render($src, $dst) {
  $dir = Split-Path $dst; if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  $ext = [IO.Path]::GetExtension($src).ToLowerInvariant()
  $textExt = @('.md', '.sh', '.service', '.timer', '.conf', '.json', '.py', '.ts', '.yml', '.txt', '.ini', '.jinja', '.ps1', '.cmd')
  if ($textExt -contains $ext -or [IO.Path]::GetExtension($src) -eq '') {
    $t = [IO.File]::ReadAllText($src)
    $t = $t.Replace('__MINIV_STACK_HOME__', $Prefix).Replace('__MINIV_MODELS_DIR__', $ModelsDir).Replace('__HOME__', $env:USERPROFILE).Replace('__MINIV_BUILD_DIR__', $BuildDir)
    [IO.File]::WriteAllText($dst, $t, (New-Object Text.UTF8Encoding $false))
  } else { Copy-Item $src $dst -Force }
}
foreach ($d in 'router', 'lanes', 'ops', 'docs', 'recipes', 'integrations', 'optional', 'engine\patches') {
  Get-ChildItem (Join-Path $RepoDir $d) -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring($RepoDir.Length + 1)
    Render $_.FullName (Join-Path $Prefix $rel)
  }
}
Copy-Item (Join-Path $RepoDir 'README.md') $Prefix -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $RepoDir 'LICENSE') $Prefix -Force -ErrorAction SilentlyContinue
$ini = Join-Path $Prefix 'router\miniv-router-models.ini'
if (-not (Test-Path $ini)) { Render (Join-Path $RepoDir 'router\miniv-router-models.ini.template') $ini }

# --- start/stop scripts: mirror the production ExecStart (zz-cache-ram.conf) without the Linux-only bits ---
$flags = '--host 127.0.0.1 --port 9161 --models-preset "{ini}" --models-max 1 --parallel 1 --decision-seqs 12 --cache-ram 4096 --props --metrics --slots'
$dropin = Join-Path $RepoDir 'ops\systemd\miniv-router.service.d\zz-cache-ram.conf'
if (Test-Path $dropin) {
  $line = (Get-Content $dropin | Where-Object { $_ -match '^ExecStart=\S+' } | Select-Object -Last 1)
  if ($line) { $flags = ($line -replace '^ExecStart=\S+\s+', '') -replace ' --path\s+\S+', '' -replace '__MINIV_STACK_HOME__', $Prefix }
}
$start = @"
@echo off
REM MiniV router (production flags). Close this window or run stop-router.cmd to stop.
set PATH=$env:VULKAN_SDK\bin;$env:PATH
set LD_LIBRARY_PATH=$EngineSrc\$BuildDir\bin
cd /d "$Prefix\router"
"$Exe" $flags
"@
[IO.File]::WriteAllText((Join-Path $Prefix 'start-router.cmd'), $start, (New-Object Text.ASCIIEncoding))
[IO.File]::WriteAllText((Join-Path $Prefix 'stop-router.cmd'), "@echo off`r`ntaskkill /IM llama-server.exe /F`r`n", (New-Object Text.ASCIIEncoding))

# --- optional logon task + health wait + smoke ---
if (-not $NoStart) {
  if (-not $NoTask) {
    Say "Registering logon task 'MiniV Router'"
    schtasks /Create /SC ONLOGON /TN "MiniV Router" /TR "`"$Prefix\start-router.cmd`"" /F | Out-Null
  }
  if (-not (Get-Process llama-server -ErrorAction SilentlyContinue)) { Start-Process -FilePath (Join-Path $Prefix 'start-router.cmd') -WindowStyle Minimized }
  Info 'waiting for /health (first model load can take ~60-90 s)...'
  $ok = $false
  foreach ($i in 1..90) { try { Invoke-RestMethod "$RouterUrl/health" -TimeoutSec 3 | Out-Null; $ok = $true; break } catch { Start-Sleep -Seconds 2 } }
  if (-not $ok) { Die "router did not become healthy on $RouterUrl" }
  try { $m = Invoke-RestMethod "$RouterUrl/v1/models" -TimeoutSec 10; Info ("models: " + (($m.data | ForEach-Object { $_.id + '=' + $_.status.value }) -join ', ')) } catch { Info "smoke could not list models: $_" }
}
Say 'Done'
Write-Host ""
Write-Host "  Router API     $RouterUrl  (OpenAI-compatible)"
Write-Host "  Router web UI  $RouterUrl"
Write-Host "  Presets        $ini   <- point [model] paths at your GGUF files, then restart start-router.cmd"
Write-Host "  Docs           $Prefix\docs\  - recipes: $Prefix\recipes\"
Write-Host "  Stop           $Prefix\stop-router.cmd   Remove task: schtasks /Delete /TN `"MiniV Router`" /F"
