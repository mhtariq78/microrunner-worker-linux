param([Parameter(Mandatory)][string]$CachedViteModules,[string]$BuildDistro='Ubuntu',[string]$ProbeDistro='MicroRunner-Core')
$ErrorActionPreference='Stop'
$r=Split-Path -Parent $PSScriptRoot
$d=Join-Path $r 'desktop'
$relative='VM-Reinstall-Worker-v2/builds/MicroRunner-Linux/v3-preview'
$out=Join-Path $r $relative
$linux=((wsl.exe -d $BuildDistro -- wslpath -a ($r.Replace([char]92,[char]47))) -join [string]::Empty).Trim()
if(!$linux -or $LASTEXITCODE){throw 'Cannot resolve the project path within WSL.'}
$instruction='set -eu; cd "$1/console"; out="$1/$2"; mkdir -p "$out"; export CARGO_TARGET_DIR="$out/target"; cargo test --locked --offline; RUSTFLAGS="-C target-feature=+crt-static" cargo build --release --locked --offline; install -m 0755 "$CARGO_TARGET_DIR/release/microrunner-linux" "$out/microrunner-linux"'
($instruction + "`n# end") | wsl.exe -d $BuildDistro -- bash -s -- $linux $relative
if($LASTEXITCODE){throw 'Rust build failed.'}
$bin="$linux/$relative/microrunner-linux"
$worker=((wsl.exe -d $ProbeDistro -- $bin --snapshot-json worker) -join '') | ConvertFrom-Json
if($LASTEXITCODE){throw 'Worker diagnostics failed.'}
$runtime=((wsl.exe -d $ProbeDistro -- $bin --snapshot-json runtime) -join '') | ConvertFrom-Json
if($LASTEXITCODE){throw 'Runtime diagnostics failed.'}
[IO.File]::WriteAllText("$d\src\linux-preview-snapshot.json",(ConvertTo-Json -Compress -Depth 12 -InputObject @{worker=$worker;runtime=$runtime}),[Text.UTF8Encoding]::new($false))
$modules=(Resolve-Path -LiteralPath $CachedViteModules).Path
if(!(Test-Path "$modules\vite\bin\vite.js")){throw 'Vite was not found in the supplied V3 cache.'}
if(!(Test-Path "$d\node_modules")){New-Item -ItemType Junction -Path "$d\node_modules" -Target $modules | Out-Null}
Push-Location -LiteralPath $d
try {
  & node.exe 'node_modules/vite/bin/vite.js' build
  if($LASTEXITCODE){throw 'V3 build failed.'}
  & node.exe --test src/call-routes.test.js src/channel-settings.test.js src/private-test-preferences.test.js src/service-lane-details.test.js
  if($LASTEXITCODE){throw 'V3 regression tests failed.'}
  $chrome='C:\Program Files\Google\Chrome\Application\chrome.exe'
  if(!(Test-Path -LiteralPath $chrome)){$chrome=''}
  & node.exe tests/linux-preview-smoke.mjs "$d\dist" $chrome "$out\v3-runtime-preview.png"
  if($LASTEXITCODE){throw 'V3 browser smoke failed.'}
} finally {Pop-Location}
Write-Output "V3 preview built and tested: $d\dist"
