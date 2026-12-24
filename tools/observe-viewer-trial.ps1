#requires -Version 7.4
<#
Home-side observer for a physically authorized viewer-only trial.
Never attempts to grant SSH, bypass TLS, or restart a Worker; accepts only a
root-owned challenge in the private operator spool and signs exact HTML bytes.
The SSH listener must already have a valid, separately approved key grant.
#>
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Address,
 [ValidateRange(1,65535)][int]$SshPort=18822,
 [ValidateRange(1,65535)][int]$HttpsPort=18799,
 [Parameter(Mandatory)][string]$KnownHosts,
 [Parameter(Mandatory)][string]$IdentityKey,
 [Parameter(Mandatory)][string]$ObserverKey,
 [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{40}$')][string]$ViewerCertificateThumbprint,
 [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedHtmlSha256,
 [ValidateRange(5,180)][int]$TimeoutSeconds=165
)
$ErrorActionPreference='Stop'
$ip=[Net.IPAddress]::Parse($Address)
if($ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or $ip.ToString() -cne $Address){throw 'Canonical IPv4 required'}
$b=$ip.GetAddressBytes()
if(!($b[0] -eq 10 -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168))){throw 'Private LAN address required'}
$known=(Resolve-Path -LiteralPath $KnownHosts).Path
$id=(Resolve-Path -LiteralPath $IdentityKey).Path
$observer=(Resolve-Path -LiteralPath $ObserverKey).Path
$cert=Get-Item -LiteralPath ('Cert:\CurrentUser\My\'+$ViewerCertificateThumbprint)
if(!$cert.HasPrivateKey){throw 'Existing paired viewer certificate unavailable'}
$ssh=Join-Path $env:WINDIR 'System32\OpenSSH\ssh.exe'
$scp=Join-Path $env:WINDIR 'System32\OpenSSH\scp.exe'
$keygen=Join-Path $env:WINDIR 'System32\OpenSSH\ssh-keygen.exe'
$peer='mr-admin@'+$Address
$opts=@('-o','StrictHostKeyChecking=yes','-o',('UserKnownHostsFile='+$known),'-o','GlobalKnownHostsFile=NUL','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','ConnectTimeout=5','-o','KexAlgorithms=curve25519-sha256','-i',$id)
# Remote shell uses constant commands and only root-owned public challenges.
$read='for f in "$HOME/mr-v3-review"/challenge-*.json; do if test -f "$f" && test ! -L "$f" && test "$(stat -c %u "$f")" = 0 && test "$(stat -c %s "$f")" -le 512; then cat "$f"; fi; done'
$clock=[Diagnostics.Stopwatch]::StartNew()
$handler=[Net.Http.HttpClientHandler]::new()
[void]$handler.ClientCertificates.Add($cert)
$handler.AllowAutoRedirect=$false
$http=[Net.Http.HttpClient]::new($handler)
$http.Timeout=[TimeSpan]::FromSeconds(5)
try{
 while($clock.Elapsed.TotalSeconds -lt $TimeoutSeconds){
  $lines=& $ssh -p $SshPort @opts $peer $read
  if($LASTEXITCODE -ne 0){throw 'Approved SSH session unavailable'}
  $valid=@()
  foreach($line in $lines){
   try{
    $x=ConvertFrom-Json -InputObject $line -AsHashtable
    if($x.Count -eq 4 -and $x.schema -eq 1 -and $x.nonce -cmatch '^[a-f0-9]{16}$' -and
       $x.html_sha256 -ceq $ExpectedHtmlSha256 -and $x.expires -gt [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -and
       $x.expires -le ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()+180)){$valid+=,$x}
   }catch{}
  }
  if($valid.Count -gt 1){throw 'More than one active scoped challenge'}
  if($valid.Count -eq 1){
   $x=$valid[0]
   $response=$null
   try{
    $response=$http.GetAsync('https://'+$Address+':'+$HttpsPort+'/').GetAwaiter().GetResult()
    $raw=$response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult()
    $actual=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($raw)).ToLowerInvariant()
    if([int]$response.StatusCode -eq 200 -and $actual -ceq $ExpectedHtmlSha256){
     $proofDir=Join-Path ([IO.Path]::GetTempPath()) ('mr-viewer-proof-'+[guid]::NewGuid().ToString('N'))
     [void][IO.Directory]::CreateDirectory($proofDir)
     $message=Join-Path $proofDir 'proof'
     $signature=$message+'.sig'
     try{
      $tuple=@('microrunner-viewer-trial-v1',$x.nonce,$actual,[string]$x.expires,'') -join [char]10
      [IO.File]::WriteAllText($message,$tuple,[Text.UTF8Encoding]::new($false))
      & $keygen -Y sign -f $observer -n 'microrunner-viewer-trial-v1' $message
      if($LASTEXITCODE -ne 0){throw 'Observer signature failed'}
      $rawSig=[IO.File]::ReadAllText($signature).Replace("`r`n","`n")
      [IO.File]::WriteAllText($signature,$rawSig,[Text.UTF8Encoding]::new($false))
      $name='proof-'+$x.nonce+'.sig'
      $remote='mr-v3-review/'+$name+'.partial'
      & $scp -P $SshPort @opts $signature ("${peer}:"+$remote)
      if($LASTEXITCODE -ne 0){throw 'Proof transfer failed'}
      & $ssh -p $SshPort @opts $peer ('umask 077; mv -- "$HOME/mr-v3-review/'+$name+'.partial" "$HOME/mr-v3-review/'+$name+'"')
      if($LASTEXITCODE -ne 0){throw 'Proof publication failed'}
      Write-Output ('SIGNED_VIEWER_PROOF_SENT '+$x.nonce+' '+$actual)
      return
     }finally{
      if(Test-Path -LiteralPath $message){Remove-Item -LiteralPath $message}
      if(Test-Path -LiteralPath $signature){Remove-Item -LiteralPath $signature}
      if(Test-Path -LiteralPath $proofDir){Remove-Item -LiteralPath $proofDir}
     }
    }
   }catch{
    if($response -and [int]$response.StatusCode -eq 200){throw}
   }finally{if($response){$response.Dispose()}}
  }
  Start-Sleep -Milliseconds 500
 }
 throw 'No exact mTLS viewer proof before trial deadline; rollback remains armed'
}finally{$http.Dispose()}
