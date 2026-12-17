#requires -Version 7
[CmdletBinding()]
param([Parameter(Mandatory)][string]$ArtifactsRoot,[Parameter(Mandatory)][string]$ScratchRoot)
$ErrorActionPreference='Stop'
$bin=Join-Path $PSHOME 'pwsh.exe'
$runner=Join-Path $PSScriptRoot 'Invoke-PodmanQualificationBatch.ps1'
$catalog=(Get-Content -LiteralPath "$PSScriptRoot\manifest.json" -Raw|ConvertFrom-Json).fixtures
$parent=(Resolve-Path -LiteralPath $ScratchRoot).ProviderPath.TrimEnd('\')
$work=Join-Path $parent ('batch-contract-test-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work|Out-Null
function Assert($ok,[string]$message){if(-not $ok){throw $message}}
try{
    $targetRoot=New-Item -ItemType Directory -Path "$work\fixtures"
    $image=$catalog|Where-Object {$_.id -eq 'image-reducer'}
    foreach($f in $image.files){
        $target=Join-Path $targetRoot.FullName $f.source
        [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target))
        Copy-Item -LiteralPath (Join-Path $ArtifactsRoot $f.source) -Destination $target
    }
    $first="$work\missing.json"
    & $bin -NoProfile -File $runner -ArtifactsRoot $targetRoot.FullName -Report $first -Service data-to-excel,image-reducer -VerifyInputs
    Assert ($LASTEXITCODE -eq 2) 'Missing input must produce exit 2'
    $doc=Get-Content -LiteralPath $first -Raw|ConvertFrom-Json
    Assert ($doc.results.Count -eq 2 -and $doc.results[0].result -eq 'blocked' -and $doc.results[1].result -eq 'inputs_verified') 'Independent fixture did not continue after blocked predecessor'
    Assert ($doc.review_only -and -not $doc.production_changes -and -not $doc.eligible_for_protected_validation.Count -and -not $doc.customer_enable_service_ids.Count) 'Inputs-only run must never mark candidates passed or eligible'
    $png=Join-Path $targetRoot.FullName (($image.files|Where-Object {$_.target -eq 'fixture.png'}).source)
    [IO.File]::AppendAllText($png,'tamper')
    $second="$work\tampered.json"
    & $bin -NoProfile -File $runner -ArtifactsRoot $targetRoot.FullName -Report $second -Service image-reducer -VerifyInputs
    Assert ($LASTEXITCODE -eq 2) 'Tampered fixture must produce exit 2'
    $doc=Get-Content -LiteralPath $second -Raw|ConvertFrom-Json
    Assert ($doc.results[0].result -eq 'blocked' -and $doc.results[0].reason -like 'Checksum mismatch:*') 'Tampered fixture was not refused'
    Assert (-not $doc.customer_enable_service_ids.Count) 'No report may set customer eligibility'
    $third="$work\unknown.json"
    & $bin -NoProfile -File $runner -ArtifactsRoot $targetRoot.FullName -Report $third -Service nonexistent-fixture -VerifyInputs 2>$null
    Assert ($LASTEXITCODE -ne 0 -and -not (Test-Path -LiteralPath $third)) 'Unknown filter must fail before writing a report'
    Write-Host 'PASS: blocked fixture isolation, checksum refusal, unknown service, targeted filter, no promotion from input verification.'
}finally{
    $resolved=(Resolve-Path -LiteralPath $work).ProviderPath
    if($resolved -ne $work -or (Split-Path -Parent $resolved) -ne $parent -or (Split-Path -Leaf $resolved) -notmatch '\Abatch-contract-test-[0-9a-f]{32}\z'){throw 'Refusing to clean unverified test directory.'}
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
