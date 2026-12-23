#requires -Version 7.4
<#
One temporary transfer of an independently verified review archive to the exact
private Debian guest. No firewall edits, trust-store imports, SSH activation,
directory listing, arbitrary files or commands. Start only with the operator
present at the guest console; it automatically closes after success or expiry.
#>
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Package,
 [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedSha256,
 [Parameter(Mandatory)][string]$BindAddress,
 [Parameter(Mandatory)][string]$PeerAddress,
 [ValidateRange(0,65535)][int]$Port=0,
 [ValidateRange(16,30)][int]$PrefixLength=24,
 [ValidateRange(30,300)][int]$LifetimeSeconds=180,
 [switch]$TestLoopback
)
$ErrorActionPreference='Stop'
function Get-ExactIPv4([string]$Address){
 $ip=[Net.IPAddress]::Parse($Address)
 if($ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or $ip.ToString() -cne $Address){throw 'Expected canonical IPv4 address'}
 return $ip
}
function Is-Private([Net.IPAddress]$Ip){
 $b=$Ip.GetAddressBytes()
 return ($b[0] -eq 10 -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168)) -and $b[3] -ne 0 -and $b[3] -ne 255
}
function Read-LineBounded([IO.Stream]$Stream,[Diagnostics.Stopwatch]$Clock,[int]$Lifetime,[int]$Max=2048){
 $buf=[Collections.Generic.List[byte]]::new()
 while($buf.Count -lt $Max){
  if($Clock.Elapsed.TotalSeconds -ge $Lifetime){throw 'Transfer expired'}
  $n=$Stream.ReadByte()
  if($n -lt 0){if($buf.Count -eq 0){return $null};throw 'Truncated HTTP line'}
  if($n -eq 13){if($Clock.Elapsed.TotalSeconds -ge $Lifetime -or $Stream.ReadByte() -ne 10){throw 'Invalid HTTP line'};return [Text.Encoding]::ASCII.GetString($buf.ToArray())}
  if($n -ne 9 -and ($n -lt 32 -or $n -gt 126)){throw 'Invalid HTTP byte'}
  $buf.Add([byte]$n)
 }
 throw 'Oversized HTTP line'
}
function Write-Ascii([IO.Stream]$Stream,[string]$Value){
 $b=[Text.Encoding]::ASCII.GetBytes($Value)
 $Stream.Write($b,0,$b.Length)
}
$bind=Get-ExactIPv4 $BindAddress
$peer=Get-ExactIPv4 $PeerAddress
if($TestLoopback){
 if($BindAddress -cne '127.0.0.1' -or $PeerAddress -cne '127.0.0.1'){throw 'Loopback test requires exact localhost'}
}else{
 if(!(Is-Private $bind) -or !(Is-Private $peer) -or $bind.Equals($peer)){throw 'Use distinct private same-LAN addresses'}
 $a=$bind.GetAddressBytes();$b=$peer.GetAddressBytes()
 for($bit=0;$bit -lt $PrefixLength;$bit++){
  $i=[int][Math]::Floor($bit/8);$mask=1 -shl (7-($bit%8))
  if(($a[$i] -band $mask) -ne ($b[$i] -band $mask)){throw 'Only the exact peer on the same reviewed private subnet is supported'}
 }
}
$path=(Resolve-Path -LiteralPath $Package).Path
$item=Get-Item -LiteralPath $path
if($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -lt 1 -or $item.Length -gt 300MB){throw 'Unexpected archive'}
$file=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::Read)
$key=$null;$cng=$null;$keyName=$null;$cert=$null;$listener=$null
try{
 $actual=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($file)).ToLowerInvariant()
 if($actual -cne $ExpectedSha256){throw 'Archive digest does not match independently reviewed release'}
 $file.Position=0
 # Schannel cannot use an ephemeral OpenSSL-style private key. Use a
 # unique non-exportable per-user CNG key, never install a certificate in
 # the trust store, and delete this exact generated key in finally.
 $keyName='MicroRunner-ReviewTransfer-'+[Guid]::NewGuid().ToString('N')
 $keyParams=[Security.Cryptography.CngKeyCreationParameters]::new()
 $keyParams.Provider=[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider
 $keyParams.KeyUsage=[Security.Cryptography.CngKeyUsages]::Signing
 $keyParams.ExportPolicy=[Security.Cryptography.CngExportPolicies]::None
 $cng=[Security.Cryptography.CngKey]::Create([Security.Cryptography.CngAlgorithm]::ECDsaP256,$keyName,$keyParams)
 $key=[Security.Cryptography.ECDsaCng]::new($cng)
 $req=[Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=MicroRunner temporary private transfer',$key,[Security.Cryptography.HashAlgorithmName]::SHA256)
 $san=[Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
 $san.AddIpAddress($bind)
 $req.CertificateExtensions.Add($san.Build())
 $req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]::new($true,$true,0,$true))
 $usage=[Security.Cryptography.X509Certificates.X509KeyUsageFlags]::DigitalSignature -bor [Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign
 $req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509KeyUsageExtension]::new($usage,$true))
 $oids=[Security.Cryptography.OidCollection]::new()
 [void]$oids.Add([Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.1'))
 $req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($oids,$true))
 $cert=$req.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-1),[DateTimeOffset]::UtcNow.AddMinutes(10))
 $raw=$cert.Export([Security.Cryptography.X509Certificates.X509ContentType]::Cert)
 $pin=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($raw)).ToLowerInvariant()
 $token=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)).ToLowerInvariant()
 $listener=[Net.Sockets.TcpListener]::new($bind,$Port)
 $listener.Start(4)
 $actualPort=([Net.IPEndPoint]$listener.LocalEndpoint).Port
 $clock=[Diagnostics.Stopwatch]::StartNew()
 $metadata=@{state='armed';address=$BindAddress;port=$actualPort;peer=$PeerAddress;route="/$token/bundle";certificateSha256=$pin;archiveSha256=$actual;expiresUtc=[DateTimeOffset]::UtcNow.AddSeconds($LifetimeSeconds).ToString('o');temporaryKeyName=$keyName}
 if($TestLoopback){$metadata['certificateDer']=[Convert]::ToBase64String($raw);$metadata['fixtureKeyName']=$keyName}
 Write-Output ($metadata|ConvertTo-Json -Compress)
 $success=$false;$attempts=0
 while(!$success -and $attempts -lt 12 -and $clock.Elapsed.TotalSeconds -lt $LifetimeSeconds){
  if(!$listener.Pending()){Start-Sleep -Milliseconds 100;continue}
  $client=$listener.AcceptTcpClient();$attempts++
  $tls=$null;$cancel=$null
  try{
   if(!([Net.IPEndPoint]$client.Client.RemoteEndPoint).Address.Equals($peer)){continue}
   $client.ReceiveTimeout=6000;$client.SendTimeout=10000
   $tls=[Net.Security.SslStream]::new($client.GetStream(),$false)
   $tls.ReadTimeout=6000;$tls.WriteTimeout=10000
   $options=[Net.Security.SslServerAuthenticationOptions]::new()
   $options.ServerCertificate=$cert
   $options.EnabledSslProtocols=[Security.Authentication.SslProtocols]::Tls12 -bor [Security.Authentication.SslProtocols]::Tls13
   $cancel=[Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds(8))
   $tls.AuthenticateAsServerAsync($options,$cancel.Token).GetAwaiter().GetResult()
   $line=Read-LineBounded $tls $clock $LifetimeSeconds
   if($null -eq $line){continue} # certificate retrieval only; never a grant
   $headers=[Collections.Generic.Dictionary[string,string]]::new([StringComparer]::OrdinalIgnoreCase)
   $size=0
   while($true){
    $h=Read-LineBounded $tls $clock $LifetimeSeconds
    if($null -eq $h){throw 'Incomplete request'}
    if($h.Length -eq 0){break}
    $size+=$h.Length
    if($headers.Count -ge 24 -or $size -gt 8192 -or $h -cnotmatch '^([A-Za-z0-9-]+):[ \t]*(.{0,1024})$'){throw 'Invalid request header'}
    if($headers.ContainsKey($Matches[1])){throw 'Duplicate request header'}
    $headers.Add($Matches[1],$Matches[2])
   }
   $forbidden=@('Transfer-Encoding','Range','Cookie','Origin','Authorization','Expect')|Where-Object {$headers.ContainsKey($_)}
   if($line -cne "GET /$token/bundle HTTP/1.1" -or !$headers.ContainsKey('Host') -or $headers['Host'] -cne "${BindAddress}:$actualPort" -or $forbidden -or ($headers.ContainsKey('Content-Length') -and $headers['Content-Length'] -ne '0')){
    Write-Ascii $tls "HTTP/1.1 404 Not Found`r`nContent-Length: 0`r`nCache-Control: no-store`r`nConnection: close`r`n`r`n"
    continue
   }
   if($clock.Elapsed.TotalSeconds -ge $LifetimeSeconds){continue}
   Write-Ascii $tls "HTTP/1.1 200 OK`r`nContent-Type: application/octet-stream`r`nContent-Length: $($file.Length)`r`nCache-Control: no-store`r`nConnection: close`r`n`r`n"
   $file.Position=0
   $chunk=[byte[]]::new(65536)
   while(($n=$file.Read($chunk,0,$chunk.Length)) -gt 0){
    if($clock.Elapsed.TotalSeconds -ge $LifetimeSeconds){throw 'Transfer expired'}
    $tls.Write($chunk,0,$n)
   }
   $tls.Flush()
   $success=$true
  }catch{
   if($TestLoopback){[Console]::Error.WriteLine("Fixture failure type: "+$_.Exception.GetType().Name+"; "+$_.Exception.Message)}
   # Do not print URLs, bearer path, headers, or private certificate details.
   # Wrong CA, truncated request and incomplete transfer are only failed attempts.
  }finally{
   if($cancel){$cancel.Dispose()}
   if($tls){$tls.Dispose()}
   $client.Dispose()
  }
 }
 if($success){$result='transfer-sent'}else{$result='expired-or-attempt-limit'}
}finally{
 try{
  if($listener){$listener.Stop()}
  if($cert){$cert.Dispose()}
  if($key){$key.Dispose()}
  if($cng){try{$cng.Delete()}finally{$cng.Dispose()}}
  if($keyName -and [Security.Cryptography.CngKey]::Exists($keyName,[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider)){throw "Temporary transfer key cleanup failed"}
 }finally{$file.Dispose()}
}
Write-Output (@{state=$result;listenerClosed=$true}|ConvertTo-Json -Compress)
