#requires -Version 7.4
[CmdletBinding(DefaultParameterSetName='Image')]
param(
 [Parameter(ParameterSetName='Image',Mandatory)][string]$QrImage,
 [Parameter(ParameterSetName='Text',Mandatory)][string]$QrFile,
 [string]$DecoderPath=(Join-Path $PSScriptRoot 'zxing-net8.0-0.16.11.dll')
)
# The invite must be the distinct physical SSH authorization, not an HTTPS
# Admin certificate. No connection is opened and no existing keys are replaced.
$sourceFile=if($PSCmdlet.ParameterSetName -eq 'Image'){$QrImage}else{$QrFile}
$isImage=$PSCmdlet.ParameterSetName -eq 'Image'
$verifiedDecoder=$DecoderPath
. (Join-Path $PSScriptRoot 'admin-worker-pair.ps1') -QrFile 'function-loader' -DecoderPath $verifiedDecoder
$raw=if($isImage){Read-MRPairImage $sourceFile $verifiedDecoder}else{[IO.File]::ReadAllText((Resolve-Path -LiteralPath $sourceFile).Path)}
if(!$raw.StartsWith("MRSSH1"+[char]10) -and !$raw.StartsWith("MRSSH1"+[char]13+[char]10)){throw 'Use the distinct physical SSH recovery QR, not browser pairing.'}
$inv=ConvertFrom-MRPairInvitation ('MRPAIR1'+$raw.Substring(6));$raw=$null
# Refuse an unencrypted newly generated administrative key before any grant
# request. Read only the standard OpenSSH format header; never print key data.
function Assert-ProtectedOpenSshKey([string]$Path){
 $raw=$null
 try{
  $armour=[IO.File]::ReadAllText($Path)
  $parsed=[regex]::Match($armour,'(?s)^-----BEGIN OPENSSH PRIVATE KEY-----\s+([A-Za-z0-9+/=\s]+)-----END OPENSSH PRIVATE KEY-----\s*$')
  if($armour.Length -gt 32768 -or !$parsed.Success){throw 'Unexpected newly generated OpenSSH key format.'}
  $raw=[Convert]::FromBase64String(($parsed.Groups[1].Value -replace '\s',''))
  $magic=[Text.Encoding]::ASCII.GetBytes("openssh-key-v1"+[char]0)
  if($raw.Length -lt 24 -or [Convert]::ToBase64String([byte[]]$raw[0..14]) -cne [Convert]::ToBase64String($magic)){throw 'Unexpected OpenSSH header.'}
  $offset=15
  function Read-HeaderString{
   if($offset+4 -gt $raw.Length){throw 'Truncated OpenSSH header.'}
   $len=([uint32]$raw[$offset] -shl 24) -bor ([uint32]$raw[$offset+1] -shl 16) -bor ([uint32]$raw[$offset+2] -shl 8) -bor [uint32]$raw[$offset+3]
   if($len -lt 1 -or $len -gt 64 -or $offset+4+$len -gt $raw.Length){throw 'Invalid OpenSSH header field.'}
   return @{Value=[Text.Encoding]::ASCII.GetString($raw,$offset+4,[int]$len);Next=($offset+4+[int]$len)}
  }
  $cipher=Read-HeaderString;$offset=$cipher.Next
  $kdf=Read-HeaderString
  if($cipher.Value -eq 'none' -or $kdf.Value -cne 'bcrypt'){throw 'SSH recovery requires a passphrase-protected local key. No key was granted; rerun and choose a passphrase.'}
 }finally{
  if($raw){[Array]::Clear($raw,0,$raw.Length)}
  $armour=$null
 }
}
function Get-PublicFingerprint([string]$PublicKey){
 if($PublicKey -cnotmatch '^ssh-ed25519 [A-Za-z0-9+/]{68}$'){throw 'Invalid Ed25519 public key.'}
 $wire=[Convert]::FromBase64String(($PublicKey -split ' ')[1])
 $prefix=[byte[]](0,0,0,11,115,115,104,45,101,100,50,53,53,49,57,0,0,0,32)
 if($wire.Length -ne 51 -or [Convert]::ToBase64String($wire[0..18]) -cne [Convert]::ToBase64String($prefix)){throw 'Invalid public key wire format.'}
 return 'SHA256:'+([Convert]::ToBase64String([Security.Cryptography.SHA256]::HashData($wire)).TrimEnd('='))
}
try{
 $sshKeygen=Join-Path $env:WINDIR 'System32\OpenSSH\ssh-keygen.exe'
 if(!(Test-Path -LiteralPath $sshKeygen)){throw 'Windows OpenSSH client is unavailable; no installation was attempted.'}
 $out=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ('MicroRunner\RecoverySSH\'+[Guid]::NewGuid().ToString('N'))
 if(Test-Path -LiteralPath $out){throw 'Choose a new key folder.'}
 [void][IO.Directory]::CreateDirectory($out)
 $key=Join-Path $out 'recovery-key'
 Write-Host ("Create a separate key for mr-admin recovery at "+$inv.Address+". Choose a passphrase; only your public key will leave this PC.")
 & $sshKeygen -q -t ed25519 -C 'MicroRunner recovery' -f $key
 if($LASTEXITCODE -ne 0){throw 'Local key generation not completed.'}
 Assert-ProtectedOpenSshKey $key
 $parts=([IO.File]::ReadAllText($key+'.pub').Trim()) -split '\s+'
 $public=$parts[0]+' '+$parts[1]
 $localPin=Get-PublicFingerprint $public
 $message=Join-Path $out 'one-time-challenge'
 $signatureFile=$message+'.sig'
 try{
  $challenge=@('microrunner-recovery-v1',$inv.Worker,$inv.Token,$inv.Address,'18822',[string]$inv.Expiry,'') -join [char]10
  [IO.File]::WriteAllText($message,$challenge,[Text.UTF8Encoding]::new($false))
  & $sshKeygen -Y sign -f $key -n 'microrunner-recovery-v1' $message
  if($LASTEXITCODE -ne 0){throw 'Local SSH proof was not completed.'}
  $signature=[IO.File]::ReadAllText($signatureFile).Replace(([string][char]13+[char]10),[string][char]10)
  $request=ConvertTo-Json -Compress @{worker=$inv.Worker;token=$inv.Token;public_key=$public;signature=$signature}
  $http=New-MRPairHttp $inv.CA
  try{$answer=Invoke-MRPairRequest $http POST ('https://'+$inv.Address+':18800/pair/v1/ssh') $request}
  finally{$http.Dispose()}
  $doc=[Text.Json.JsonDocument]::Parse($answer)
  try{
   $fields=@($doc.RootElement.EnumerateObject())
   if($fields.Count -ne 6 -or @($fields.Name|Sort-Object -Unique).Count -ne 6 -or $doc.RootElement.GetProperty('worker').GetString() -cne $inv.Worker -or $doc.RootElement.GetProperty('address').GetString() -cne $inv.Address -or $doc.RootElement.GetProperty('port').GetInt32() -ne 18822 -or $doc.RootElement.GetProperty('key_fingerprint').GetString() -cne $localPin){throw 'SSH recovery grant was not confirmed.'}
   $hostKey=$doc.RootElement.GetProperty('host_key').GetString()
   if((Get-PublicFingerprint $hostKey) -cne $doc.RootElement.GetProperty('host_fingerprint').GetString()){throw 'Host key fingerprint mismatch.'}
  }finally{$doc.Dispose()}
  $known=Join-Path $out 'known_hosts'
  [IO.File]::WriteAllText($known,('['+$inv.Address+']:18822 '+$hostKey+[char]10),[Text.UTF8Encoding]::new($false))
  $launch=Join-Path $out 'open-worker-recovery.ps1'
  $launcher=@'
#requires -Version 7.4
$ErrorActionPreference='Stop'
$ssh=Join-Path $env:WINDIR 'System32\OpenSSH\ssh.exe'
& $ssh -p 18822 -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=NUL -o ("UserKnownHostsFile="+(Join-Path $PSScriptRoot 'known_hosts')) -o IdentitiesOnly=yes -i (Join-Path $PSScriptRoot 'recovery-key') 'mr-admin@WORKER_ADDRESS'
'@
  [IO.File]::WriteAllText($launch,$launcher.Replace('WORKER_ADDRESS',$inv.Address),[Text.UTF8Encoding]::new($false))
  Write-Host ("Verified SSH host pin and public grant. Open recovery using "+$launch)
 }finally{
  foreach($f in @($message,$signatureFile)){if(Test-Path -LiteralPath $f){Remove-Item -LiteralPath $f}}
 }
}finally{$inv.CA.Dispose()}
