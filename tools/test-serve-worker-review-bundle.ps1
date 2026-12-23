#requires -Version 7.4
param([Parameter(Mandatory)][string]$Package,[Parameter(Mandatory)][string]$ExpectedSha256)
$ErrorActionPreference='Stop'
$tool=Join-Path $PSScriptRoot 'serve-worker-review-bundle.ps1'
$archive=(Resolve-Path -LiteralPath $Package).Path
$tmp=Join-Path $env:TEMP ('mr-transfer-test-'+[Guid]::NewGuid().ToString('N'));[void][IO.Directory]::CreateDirectory($tmp)
$out=Join-Path $tmp 'out.txt';$err=Join-Path $tmp 'err.txt';$ca=Join-Path $tmp 'ca.pem';$recv=Join-Path $tmp 'received.tar.gz';$proc=$null;$m=$null
try{
 $proc=Start-Process -FilePath (Get-Command pwsh).Source -ArgumentList @('-NoProfile','-File',('"'+$tool+'"'),'-Package',('"'+$archive+'"'),'-ExpectedSha256',$ExpectedSha256,'-BindAddress','127.0.0.1','-PeerAddress','127.0.0.1','-LifetimeSeconds','30','-TestLoopback') -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
 for($i=0;$i -lt 60;$i++){if($proc.HasExited){throw ('Fixture failed: '+(Get-Content $err -Raw))};if((Test-Path $out) -and (Get-Item $out).Length -gt 0){try{$m=(Get-Content $out -TotalCount 1)|ConvertFrom-Json}catch{};if($m.state -eq 'armed'){break}};Start-Sleep -Milliseconds 100}
 if($m.state -ne 'armed'){throw 'Fixture not armed'}
 $der=[Convert]::FromBase64String($m.certificateDer)
 if([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($der)).ToLowerInvariant() -cne $m.certificateSha256){throw 'Certificate pin mismatch'}
 $pem="-----BEGIN CERTIFICATE-----`n"+[Convert]::ToBase64String($der,[Base64FormattingOptions]::InsertLineBreaks)+"`n-----END CERTIFICATE-----`n"
 [IO.File]::WriteAllText($ca,$pem,[Text.ASCIIEncoding]::new())
 $url="https://127.0.0.1:$($m.port)"
 & curl.exe --silent --max-time 5 --output NUL "$url$($m.route)" 2>$null
 if($LASTEXITCODE -eq 0){throw 'Untrusted TLS accepted'}
 $wrong=& curl.exe --cacert $ca --silent --show-error --max-time 5 --output NUL --write-out '%{http_code}' "$url/wrong/bundle"
 if($LASTEXITCODE -ne 0 -or $wrong -ne '404'){throw "Wrong token result $wrong"}
 & curl.exe --cacert $ca --fail --silent --show-error --max-time 10 --output $recv "$url$($m.route)"
 if($LASTEXITCODE -ne 0){throw 'Strict verified TLS transfer failed'}
 if((Get-FileHash -LiteralPath $recv -Algorithm SHA256).Hash.ToLower() -cne $ExpectedSha256){throw 'Archive checksum mismatch'}
 if(!$proc.WaitForExit(8000)){throw 'Listener did not automatically close'}
 if($proc.ExitCode -ne 0){throw ('Fixture exit failed '+(Get-Content $err -Raw))}
 $last=Get-Content -LiteralPath $out -Tail 1 | ConvertFrom-Json
 if($last.state -ne 'transfer-sent' -or !$last.listenerClosed){throw 'Missing transfer result'}
 if([Security.Cryptography.CngKey]::Exists($m.fixtureKeyName,[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider)){throw 'Fixture key remained'}
 Write-Output 'STRICT_LOOPBACK_TLS_EXACT_ARCHIVE_TRANSFER_AND_KEY_CLEANUP_PASS'
}finally{
 if($proc -and !$proc.HasExited){[void]$proc.WaitForExit(35000);if(!$proc.HasExited){Stop-Process -Id $proc.Id;[void]$proc.WaitForExit(5000)}}
 if($m -and $m.fixtureKeyName -match '^MicroRunner-ReviewTransfer-[0-9a-f]{32}$' -and [Security.Cryptography.CngKey]::Exists($m.fixtureKeyName,[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider)){ $k=[Security.Cryptography.CngKey]::Open($m.fixtureKeyName,[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider);try{$k.Delete()}finally{$k.Dispose()} }
 foreach($f in @($out,$err,$ca,$recv)){if(Test-Path -LiteralPath $f){Remove-Item -LiteralPath $f -ErrorAction SilentlyContinue}}
 Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue
}
