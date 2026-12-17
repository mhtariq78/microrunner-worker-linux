#requires -Version 7
[CmdletBinding()]
param([Parameter(Mandatory)][string]$ArtifactsRoot,[Parameter(Mandatory)][string]$Report,[string[]]$Service,[switch]$VerifyInputs)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $ArtifactsRoot).ProviderPath.TrimEnd('\')
$reportPath=[IO.Path]::GetFullPath($Report)
if(Test-Path -LiteralPath $reportPath){throw 'Use a new report path.'}
$manifest=Get-Content -Raw -LiteralPath "$PSScriptRoot\manifest.json"|ConvertFrom-Json
$catalog=@($manifest.fixtures)
if($manifest.schema -ne 1 -or @($catalog.id|Select-Object -Unique).Count -ne $catalog.Count){throw 'Invalid manifest.'}
if($Service){
    $selection=@($Service -split ',')
    foreach($id in $selection){if($id -cnotin $catalog.id){throw "Unknown fixture: $id"}}
    $catalog=@(foreach($entry in $catalog){if($selection -ccontains $entry.id){$entry}})
    if(-not $catalog.Count){throw "No selected fixtures."}
}
$distro='MicroRunner-Debian13-Review'
$wsl=Join-Path ([Environment]::SystemDirectory) 'wsl.exe'
$rows=[Collections.Generic.List[object]]::new()
$utf8=[Text.UTF8Encoding]::new($false)
$mutex=[Threading.Mutex]::new($false,'Local\MicroRunner-Debian-Review-Batch-v1')
$held=$false; $started=$false; $infraOk=$true
$batchError=$null
function Run-Wsl([string[]]$Command,[string]$File,[string]$Body,[int]$Budget=45){
    $spec=[Diagnostics.ProcessStartInfo]::new($wsl)
    $spec.UseShellExecute=$false; $spec.CreateNoWindow=$true
    $spec.RedirectStandardInput=$true; $spec.RedirectStandardOutput=$true; $spec.RedirectStandardError=$true
    foreach($arg in (@('-d',$distro,'-u','root','--exec')+$Command)){[void]$spec.ArgumentList.Add($arg)}
    [void]$spec.Environment.Remove('WSLENV')
    $p=[Diagnostics.Process]::Start($spec)
    $out=$p.StandardOutput.ReadToEndAsync(); $err=$p.StandardError.ReadToEndAsync()
    try {
        if($File){
            $src=[IO.File]::OpenRead($File)
            try{if(-not $src.CopyToAsync($p.StandardInput.BaseStream).Wait($Budget*1000)){throw 'Fixture upload timed out.'}}
            finally{$src.Dispose()}
        } elseif($Body){
            $bytes=$utf8.GetBytes($Body)
            $p.StandardInput.BaseStream.Write($bytes,0,$bytes.Length)
        }
        $p.StandardInput.Close()
        if(-not $p.WaitForExit($Budget*1000)){throw 'Review command timed out.'}
        if(-not $out.Wait(5000) -or -not $err.Wait(5000)){throw 'Review output pipe did not close.'}
        [pscustomobject]@{code=$p.ExitCode;out=$out.Result;err=$err.Result}
    } finally{
        if(-not $p.HasExited){$p.Kill();[void]$p.WaitForExit(5000)}
        $p.Dispose()
    }
}
function Must($r,[string]$label){if($r.code -ne 0){throw "$label failed (exit $($r.code)). $($r.err.Trim())"}}
function Inventory([switch]$Running){
    $cli=@('--list','--quiet');if($Running){$cli+='--running'}
    $names=& $wsl @cli
    if($LASTEXITCODE){throw 'WSL inventory unavailable.'}
    @($names|ForEach-Object {($_ -replace '\x00','').Trim().TrimStart([char]0xfeff)}|Where-Object {$_})
}
function Input-Path($f){
    $rel=[string]$f.source
    if($rel -notmatch '\A[A-Za-z0-9._/-]+\z' -or $rel.StartsWith('/') -or $rel.Split('/') -contains '..'){throw 'Unsafe input path.'}
    $full=[IO.Path]::GetFullPath((Join-Path $root $rel))
    if(-not $full.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Fixture leaves artifact root.'}
    $c=Get-Item -LiteralPath $full -ErrorAction SilentlyContinue
    if(-not $c -or $c.PSIsContainer){throw "Missing fixture: $rel"}
    while($c -and -not $c.FullName.Equals($root,[StringComparison]::OrdinalIgnoreCase)){
        if($c.Attributes -band [IO.FileAttributes]::ReparsePoint){throw "Fixture path contains a link: $rel"}
        $c=if($c -is [IO.FileInfo]){$c.Directory}else{$c.Parent}
    }
    if((Get-FileHash -LiteralPath $full).Hash -ine $f.sha256){throw "Checksum mismatch: $rel"}
    $full
}
try {
    if(-not $VerifyInputs){
        try{$held=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$held=$true}
        if(-not $held){throw 'Another batch is already active.'}
        if($distro -cnotin @(Inventory)){throw 'Isolated Debian review distro is not registered.'}
        if($distro -cin @(Inventory -Running)){throw 'The review distro is already running; this batch will not take it over.'}
        $started=$true
        Must (Run-Wsl @('/bin/sh','-ec','test "$(id -u)" = 0; . /etc/os-release; test "$ID:$VERSION_ID" = debian:13; test "$(uname -m)" = x86_64; test -d /run/systemd/system; test "$(id -u mrjob)" = 10001; command -v podman >/dev/null; for n in cpu memory pids; do grep -qw "$n" /sys/fs/cgroup/cgroup.controllers; done; umask 077; mkdir /run/mr-qualification-batch-v1')) 'Debian runtime preflight'
    }
    foreach($item in $catalog){
        $watch=[Diagnostics.Stopwatch]::StartNew()
        $new=$false;$state='blocked';$why='';$evidence='';$components=@()
        try {
            if($item.id -notmatch '\A[a-z0-9-]+\z' -or $item.mount -notmatch '\Amr-debian-[a-z0-9-]+-batch\z' -or $item.units -notmatch '\A[a-z0-9.-]+\.service(\|[a-z0-9.-]+\.service)*\z' -or $item.timeout -lt 15 -or $item.timeout -gt 540){throw 'Invalid trusted fixture definition.'}
            $files=@(foreach($f in $item.files){
                if($f.target -notmatch '\A(?:fixtures/)?[A-Za-z0-9][A-Za-z0-9_.-]*\z' -or $f.target -eq 'check.sh' -or $f.sha256 -notmatch '\A[0-9a-f]{64}\z'){throw 'Invalid fixture target or digest.'}
                [pscustomobject]@{path=(Input-Path $f);target=$f.target;sha256=$f.sha256}
            })
            $body=(Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot "$($item.id).sh")) -replace '\r\n',[string][char]10
            if(-not $body.StartsWith('#!/bin/sh')){throw 'Reviewed recipe missing.'}
            if($VerifyInputs){$state='inputs_verified';$why='Pinned inputs and recipe checked; not executed.'}
            else {
                $d="/var/tmp/$($item.mount)"
                Must (Run-Wsl @('/bin/sh','-ec','umask 077; mkdir -- "$1"','batch',$d)) 'Exclusive staging'
                $new=$true
                Must (Run-Wsl @('/bin/sh','-ec','umask 077; mkdir -- "$1/fixtures"','batch',$d)) 'Fixture directory'
                foreach($f in $files){
                    Must (Run-Wsl @('/bin/sh','-ec','umask 077; set -C; cat > "$1"; printf "%s  %s\n" "$2" "$1" | sha256sum -c','batch',"$d/$($f.target)",$f.sha256) -File $f.path -Budget 90) 'Fixture staging checksum'
                }
                if($item.id -eq 'data-to-excel'){
                    $managed=(Get-Content -Raw -LiteralPath "$PSScriptRoot\excel-managed.sh") -replace '\r\n',[string][char]10
                    Must (Run-Wsl @('/bin/sh','-ec','umask 077; set -C; cat > "$1"','batch',"$d/excel-managed.sh") -Body $managed) 'Excel helper staging'
                }
                Must (Run-Wsl @('/bin/sh','-ec','umask 077; set -C; cat > "$1"','batch',"$d/check.sh") -Body $body) 'Recipe staging'
                if($item.id -eq 'media-control-plane'){
                    $helper=(Get-Content -Raw -LiteralPath "$PSScriptRoot\media-checks.py") -replace '\r\n',[string][char]10
                    Must (Run-Wsl @('/bin/sh','-ec','umask 077; set -C; cat > "$1"','batch',"$d/fixtures/media-checks.py") -Body $helper) 'Media harness staging'
                }
                $state='fail'
                $r=Run-Wsl @('/bin/sh',"$d/check.sh") -Budget $item.timeout
                $evidence=@(($r.out+[char]10+$r.err) -split '\r?\n'|Where-Object {$_}|Select-Object -Last 24) -join [char]10
                if($item.id -eq 'media-control-plane'){
                    $components=@($r.out -split '\r?\n'|Where-Object { $_.StartsWith('MEDIA_CASE ') }|ForEach-Object { $_.Substring(11)|ConvertFrom-Json })
                    if($components.Count -ne 12 -or @($components.service|Select-Object -Unique).Count -ne 12 -or @($components|Where-Object {$_.result -ne 'pass' -or $_.live_eligible}).Count){$r.code=1}
                }
                if($r.code -eq 0 -and $r.out.Contains($item.marker)){$state='pass';$why='Expected fixture and cleanup evidence observed.'}
                else{$why="Fixture exit $($r.code), or expected evidence was missing."}
            }
        }catch{$why=$_.Exception.Message}
        finally{
            if($new){
                try{
                    Must (Run-Wsl (@('/bin/sh','-ec','d=$1; shift; for u do test ! -d "/sys/fs/cgroup/system.slice/$u"; done; test ! -L "$d"; if test -d "$d"; then rm -rf -- "$d"; fi; test ! -e "$d"','batch',$d)+@($item.units -split '\|'))) 'Fixture cleanup'
                }catch{$state='fail';$why="Isolated cleanup could not be verified: $($_.Exception.Message)"}
            }
        }
        $rows.Add([ordered]@{service=$item.id;result=$state;reason=$why;coverage=$item.coverage;elapsed_seconds=[Math]::Round($watch.Elapsed.TotalSeconds,2);components=$components;evidence=$evidence;fixture_sha256=@($item.files.sha256);customer_enable=$false})
        Write-Host "$($item.id): $state"
    }
}catch{
    $batchError=$_.Exception.Message
    foreach($item in $catalog){if($item.id -notin @($rows|ForEach-Object {$_.service})){$rows.Add([ordered]@{service=$item.id;result='blocked';reason=$batchError;customer_enable=$false})}}
}finally{
    if($started){& $wsl --terminate $distro|Out-Null;if($LASTEXITCODE){$infraOk=$false}}
    if($held){$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
if(-not $Service){foreach($x in $manifest.out_of_scope){$rows.Add([ordered]@{service=$x.id;result='blocked';reason=$x.reason;customer_enable=$false})}}
$passed=@($rows|Where-Object {$_.result -eq 'pass' -and $_.service -ne 'media-control-plane'}|ForEach-Object {$_.service})
$mode=if($VerifyInputs){'inputs-only'}else{'isolated-fixtures'}
$payload=[ordered]@{schema=1;checked_utc=[DateTime]::UtcNow.ToString('o');host=$env:COMPUTERNAME;runtime='podman-wsl2-debian13-amd64';mode=$mode;
    batch_error=$batchError;review_only=$true;production_changes=$false;distro_cleanup_verified=$infraOk;eligible_for_protected_validation=$passed;customer_enable_service_ids=@();results=$rows}
$fout=[IO.File]::Open($reportPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
try{$data=$utf8.GetBytes(($payload|ConvertTo-Json -Depth 8)+[char]10);$fout.Write($data,0,$data.Length)}finally{$fout.Dispose()}
Write-Host "Report: $reportPath"
if(-not $infraOk -or @($rows|Where-Object {$_.result -eq 'fail'}).Count){exit 1}
if($batchError -or @($rows|Where-Object {$_.result -eq 'blocked' -and $_.service -in $catalog.id}).Count){exit 2}
