#requires -Version 7.4
[CmdletBinding(DefaultParameterSetName='Image')]
param(
 [Parameter(ParameterSetName='Image',Mandatory)][string]$QrImage,
 [Parameter(ParameterSetName='Text',Mandatory)][string]$QrFile,
 [string]$DecoderPath=(Join-Path $PSScriptRoot 'zxing-net8.0-0.16.11.dll')
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'

function Read-MRPairImage([string]$Path,[string]$Decoder) {
 $dll=(Resolve-Path -LiteralPath $Decoder).Path
 if ((Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash -ne '0AAD7A70AD42A48D74F75204A9DCF05A94BB1ED66C0824F49D6F8BD08FEFB127') {throw 'Portable QR decoder hash mismatch.'}
 Add-Type -Path $dll
 $file=Get-Item -LiteralPath $Path
 if ($file.Length -lt 1 -or $file.Length -gt 16777216) {throw 'Use a cropped screenshot smaller than 16 MiB.'}
 $img=[System.Drawing.Bitmap]::FromFile($file.FullName)
 try {
  if ($img.Width -lt 1 -or $img.Height -lt 1 -or ([long]$img.Width*$img.Height) -gt 10000000) {throw 'Crop the screenshot around the QR code.'}
  $rectangle=[System.Drawing.Rectangle]::new(0,0,$img.Width,$img.Height)
  $bitmap=$img.Clone($rectangle,[System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
  try {
   $locked=$bitmap.LockBits($rectangle,[System.Drawing.Imaging.ImageLockMode]::ReadOnly,[System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
   try {
    $row=$bitmap.Width*4
    $pixels=[byte[]]::new($row*$bitmap.Height)
    for($y=0;$y -lt $bitmap.Height;$y++){
     $ptr=[IntPtr]::Add($locked.Scan0,$y*$locked.Stride)
     [Runtime.InteropServices.Marshal]::Copy($ptr,$pixels,$y*$row,$row)
    }
   } finally {$bitmap.UnlockBits($locked)}
   $reader=[ZXing.BarcodeReaderGeneric]::new()
   $reader.AutoRotate=$true
   $reader.Options.TryHarder=$true
   $reader.Options.TryInverted=$true
   $reader.Options.PossibleFormats=[System.Collections.Generic.List[ZXing.BarcodeFormat]]::new()
   $reader.Options.PossibleFormats.Add([ZXing.BarcodeFormat]::QR_CODE)
   $result=$reader.Decode($pixels,$bitmap.Width,$bitmap.Height,[ZXing.RGBLuminanceSource+BitmapFormat]::BGRA32)
   if ($null -eq $result -or $result.BarcodeFormat -ne [ZXing.BarcodeFormat]::QR_CODE) {throw 'QR could not be read. Capture a larger clear image of just the QR.'}
   return $result.Text
  } finally {$bitmap.Dispose()}
 } finally {$img.Dispose()}
}

function ConvertFrom-MRPairInvitation([string]$Text) {
 if ($Text.Length -gt 3400) {throw 'Invalid private QR invitation.'}
 $parts=($Text.Replace("`r`n","`n").TrimEnd("`n")) -split "`n"
 if ($parts.Count -ne 7 -or $parts[0] -cne 'MRPAIR1' -or $parts[1] -cnotmatch '^[a-f0-9]{32}$' -or $parts[3] -cne '18800' -or $parts[4] -cnotmatch '^[1-9][0-9]{9}$' -or $parts[5] -cnotmatch '^[A-Za-z0-9_-]{43}$' -or $parts[6] -cnotmatch '^[A-Za-z0-9_-]+$') {throw 'Invalid private QR invitation.'}
 $ip=[Net.IPAddress]::Parse($parts[2]);$a=$ip.GetAddressBytes()
 if ($ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork -or $ip.ToString() -cne $parts[2] -or -not ($a[0] -eq 127 -or $a[0] -eq 10 -or ($a[0] -eq 172 -and $a[1] -ge 16 -and $a[1] -le 31) -or ($a[0] -eq 192 -and $a[1] -eq 168))) {throw 'Invitation is not for a private IPv4 Worker.'}
 $now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();$until=[long]$parts[4]
 if ($until -le $now -or $until -gt ($now+300)) {throw 'QR invitation has expired or is not current.'}
 $b64=$parts[6].Replace('-','+').Replace('_','/')
 $b64=$b64.PadRight(($b64.Length+3)-band -4,'=')
 $raw=[Convert]::FromBase64String($b64)
 if ($raw.Length -gt 2048 -or ([Convert]::ToBase64String($raw).TrimEnd('=').Replace('+','-').Replace('/','_')) -cne $parts[6]) {throw 'Invalid public CA in QR.'}
 $ca=[Security.Cryptography.X509Certificates.X509Certificate2]::new($raw)
 try{
  $basic=@($ca.Extensions | Where-Object {$_.Oid.Value -eq '2.5.29.19'})
  $usage=@($ca.Extensions | Where-Object {$_.Oid.Value -eq '2.5.29.15'})
  if($basic.Count -ne 1 -or $usage.Count -ne 1 -or -not $basic[0].CertificateAuthority -or -not $basic[0].HasPathLengthConstraint -or $basic[0].PathLengthConstraint -ne 0 -or -not ($usage[0].KeyUsages -band [Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign) -or $ca.Subject -cne $ca.Issuer -or $ca.NotBefore.ToUniversalTime() -gt [DateTime]::UtcNow -or $ca.NotAfter.ToUniversalTime() -le [DateTimeOffset]::FromUnixTimeSeconds($until).UtcDateTime){throw 'Unexpected or expired private Worker CA.'}
  return [pscustomobject]@{Worker=$parts[1];Address=$ip.ToString();Port=18800;Expiry=$until;Token=$parts[5];CA=$ca}
 }catch{$ca.Dispose();throw}
}

function New-MRPairHttp($CA,$ClientCert=$null,$ClientIssuer=$null) {
 $handler=[Net.Http.SocketsHttpHandler]::new()
 $handler.AllowAutoRedirect=$false;$handler.UseProxy=$false;$handler.UseCookies=$false
 $handler.ConnectTimeout=[TimeSpan]::FromSeconds(5)
 $policy=[Security.Cryptography.X509Certificates.X509ChainPolicy]::new()
 $policy.TrustMode=[Security.Cryptography.X509Certificates.X509ChainTrustMode]::CustomRootTrust
 [void]$policy.CustomTrustStore.Add($CA)
 $policy.RevocationMode=[Security.Cryptography.X509Certificates.X509RevocationMode]::NoCheck
 $policy.VerificationFlags=[Security.Cryptography.X509Certificates.X509VerificationFlags]::NoFlag
 [void]$policy.ApplicationPolicy.Add([Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.1'))
 # Ordinary TLS name/IP SAN checking remains enabled. No validation callback,
 # no system trust store, no proxy, and no redirect or insecure fallback.
 $handler.SslOptions.CertificateChainPolicy=$policy
 $handler.SslOptions.EnabledSslProtocols=[Security.Authentication.SslProtocols]::Tls12 -bor [Security.Authentication.SslProtocols]::Tls13
 if($null -ne $ClientCert){
  $handler.SslOptions.ClientCertificates=[Security.Cryptography.X509Certificates.X509CertificateCollection]::new()
  [void]$handler.SslOptions.ClientCertificates.Add($ClientCert)
  if($null -ne $ClientIssuer){
   $chain=[Security.Cryptography.X509Certificates.X509Certificate2Collection]::new()
   [void]$chain.Add($ClientIssuer)
   $handler.SslOptions.ClientCertificateContext=[Net.Security.SslStreamCertificateContext]::Create($ClientCert,$chain,$true)
  }
 }
 $http=[Net.Http.HttpClient]::new($handler,$true)
 $http.Timeout=[TimeSpan]::FromSeconds(8)
 return $http
}
function Invoke-MRPairRequest($Http,[string]$Method,[string]$Url,[string]$Raw='', [int]$Limit=16384){
 $request=[Net.Http.HttpRequestMessage]::new([Net.Http.HttpMethod]::new($Method),[Uri]$Url)
 try{
  $request.Version=[Version]::new(1,1);$request.Headers.ConnectionClose=$true
  if($Method -eq 'POST'){$request.Content=[Net.Http.StringContent]::new($Raw,[Text.Encoding]::UTF8,'application/json');$request.Content.Headers.ContentType=[Net.Http.Headers.MediaTypeHeaderValue]::new('application/json')}
  $cancel=[Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds(8))
  $response=$Http.Send($request,[Net.Http.HttpCompletionOption]::ResponseHeadersRead,$cancel.Token)
  try{
   if([int]$response.StatusCode -ne 200 -or $response.Content.Headers.ContentType.MediaType -ne 'application/json'){throw 'Worker did not accept this request.'}
   if($response.Content.Headers.ContentLength -gt $Limit){throw 'Oversized Worker response.'}
   $stream=$response.Content.ReadAsStream($cancel.Token)
   try{
    $memory=[IO.MemoryStream]::new()
    try{
     $buf=[byte[]]::new(2048)
     while(($n=$stream.ReadAsync($buf,0,$buf.Length,$cancel.Token).GetAwaiter().GetResult()) -gt 0){if($memory.Length+$n -gt $Limit){throw 'Oversized Worker response.'};$memory.Write($buf,0,$n)}
     return [Text.Encoding]::UTF8.GetString($memory.ToArray())
    }finally{$memory.Dispose()}
   }finally{$stream.Dispose()}
  }finally{$response.Dispose();$cancel.Dispose()}
 }finally{$request.Dispose()}
}
function Invoke-MRPair([object]$Invitation,[Security.SecureString]$Password,[string]$Output){
 if([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge $Invitation.Expiry){throw 'QR has expired; request a fresh invitation.'}
 if([IO.Directory]::Exists($Output) -or [IO.File]::Exists($Output)){throw 'Choose a new output folder.'}
 # Schannel cannot use an ephemeral private-key handle for client TLS on
 # some Windows builds. Create a uniquely named temporary per-user CNG key,
 # export only an encrypted PFX, and remove the temporary key in finally.
 $parameters=[Security.Cryptography.CngKeyCreationParameters]::new()
 $parameters.Provider=[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider
 $parameters.ExportPolicy=[Security.Cryptography.CngExportPolicies]::AllowExport
 $parameters.KeyUsage=[Security.Cryptography.CngKeyUsages]::Signing
 $cng=[Security.Cryptography.CngKey]::Create([Security.Cryptography.CngAlgorithm]::ECDsaP256,("MicroRunner-Pairing-"+[Guid]::NewGuid().ToString('N')),$parameters)
 $key=$null
 try{
  $key=[Security.Cryptography.ECDsaCng]::new($cng)
  $csr=[Security.Cryptography.X509Certificates.CertificateRequest]::new([Security.Cryptography.X509Certificates.X500DistinguishedName]::new('CN=MicroRunner Admin device'),$key,[Security.Cryptography.HashAlgorithmName]::SHA256)
  $body=ConvertTo-Json -Compress @{worker=$Invitation.Worker;token=$Invitation.Token;csr=$csr.CreateSigningRequestPem()}
  $http=New-MRPairHttp $Invitation.CA
  try{$raw=Invoke-MRPairRequest $http POST ("https://"+$Invitation.Address+":18800/pair/v1/enroll") $body}
  finally{$http.Dispose()}
  $doc=[Text.Json.JsonDocument]::Parse($raw)
  try{
   $fields=@($doc.RootElement.EnumerateObject())
   if($fields.Count -ne 4 -or @($fields.Name | Sort-Object -Unique).Count -ne 4 -or $doc.RootElement.GetProperty('worker').GetString() -cne $Invitation.Worker){throw 'Unverified device response.'}
   $pem=$doc.RootElement.GetProperty('certificate_pem').GetString()
   $pin=$doc.RootElement.GetProperty('fingerprint').GetString()
   $leaf=[Security.Cryptography.X509Certificates.X509Certificate2]::CreateFromPem($pem)
   $issuer=[Security.Cryptography.X509Certificates.X509Certificate2]::CreateFromPem($doc.RootElement.GetProperty("issuer_pem").GetString())
  }finally{$doc.Dispose()}
  try{
   if([Convert]::ToHexString($leaf.GetCertHash([Security.Cryptography.HashAlgorithmName]::SHA256)).ToLowerInvariant() -cne $pin -or $leaf.NotBefore.ToUniversalTime() -gt [DateTime]::UtcNow -or $leaf.NotAfter.ToUniversalTime() -le [DateTime]::UtcNow){throw 'Unverified client certificate.'}
   $eku=@($leaf.Extensions | Where-Object {$_.Oid.Value -eq '2.5.29.37'})
   $bc=@($leaf.Extensions | Where-Object {$_.Oid.Value -eq '2.5.29.19'})
   if($eku.Count -ne 1 -or $eku[0].EnhancedKeyUsages.Count -ne 1 -or $eku[0].EnhancedKeyUsages[0].Value -ne '1.3.6.1.5.5.7.3.2' -or $bc.Count -ne 1 -or $bc[0].CertificateAuthority){throw 'Client certificate usage is not restricted.'}
   $pub=[Security.Cryptography.X509Certificates.ECDsaCertificateExtensions]::GetECDsaPublicKey($leaf)
   try{if([Convert]::ToBase64String($pub.ExportSubjectPublicKeyInfo()) -cne [Convert]::ToBase64String($key.ExportSubjectPublicKeyInfo())){throw 'Client certificate did not match the locally generated key.'}}
   finally{if($null -ne $pub){$pub.Dispose()}}
   $issuerBasic=@($issuer.Extensions|Where-Object {$_.Oid.Value -eq '2.5.29.19'})
   if($issuerBasic.Count -ne 1 -or !$issuerBasic[0].CertificateAuthority -or !$issuerBasic[0].HasPathLengthConstraint -or $issuerBasic[0].PathLengthConstraint -ne 0){throw 'Invalid local client issuer.'}
   $verify=[Security.Cryptography.X509Certificates.X509Chain]::new()
   try{
    $verify.ChainPolicy.TrustMode=[Security.Cryptography.X509Certificates.X509ChainTrustMode]::CustomRootTrust
    [void]$verify.ChainPolicy.CustomTrustStore.Add($issuer)
    $verify.ChainPolicy.RevocationMode=[Security.Cryptography.X509Certificates.X509RevocationMode]::NoCheck
    [void]$verify.ChainPolicy.ApplicationPolicy.Add([Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.2'))
    if(!$verify.Build($leaf)){throw 'Issued client certificate chain did not verify.'}
   }finally{$verify.Dispose()}
   $bound=[Security.Cryptography.X509Certificates.ECDsaCertificateExtensions]::CopyWithPrivateKey($leaf,$key)
   try{
    $http=New-MRPairHttp $Invitation.CA $bound $issuer
    try{[void](Invoke-MRPairRequest $http GET ("https://"+$Invitation.Address+":18799/api/v1/status") '' 65536)}
    finally{$http.Dispose()}
    $ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($Password)
    try{$secret=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr);if([string]::IsNullOrEmpty($secret)){throw 'A PFX password is required.'};$collection=[Security.Cryptography.X509Certificates.X509Certificate2Collection]::new();[void]$collection.Add($bound);[void]$collection.Add($issuer);$pfx=$collection.Export([Security.Cryptography.X509Certificates.X509ContentType]::Pfx,$secret)}
    finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr);$secret=$null}
    [void][IO.Directory]::CreateDirectory($Output)
    $target=Join-Path $Output 'worker-admin.pfx';$f=[IO.File]::Open($target,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$f.Write($pfx,0,$pfx.Length);$f.Flush($true)}finally{$f.Dispose();[Array]::Clear($pfx,0,$pfx.Length)}
    $caPath=Join-Path $Output 'worker-server-ca.cer';$f=[IO.File]::Open($caPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    try{$pubCa=$Invitation.CA.RawData;$f.Write($pubCa,0,$pubCa.Length);$f.Flush($true)}finally{$f.Dispose()}
    return [pscustomobject]@{Folder=$Output;Address=("https://"+$Invitation.Address+":18799/")}
   }finally{$bound.Dispose()}
  }finally{$leaf.Dispose();$issuer.Dispose()}
 }finally{if($null -ne $key){$key.Dispose()};try{$cng.Delete()}finally{$cng.Dispose()}}
}

# Dot-sourcing by the disposable tests loads functions only.
if($MyInvocation.InvocationName -ne '.'){
 try{
  if($PSCmdlet.ParameterSetName -eq 'Image'){$text=Read-MRPairImage $QrImage $DecoderPath}else{$text=[IO.File]::ReadAllText((Resolve-Path -LiteralPath $QrFile).Path)}
  $inv=ConvertFrom-MRPairInvitation $text;$text=$null;$pass=$null;$confirm=$null
  try{
   Write-Host ("Pair with private Worker at "+$inv.Address+" (invitation expires shortly).")
   $pass=Read-Host 'Choose a local password for the encrypted browser PFX' -AsSecureString
   if($pass.Length -lt 8){throw 'Choose a local password with at least eight characters.'}
   $confirm=Read-Host 'Confirm the local PFX password' -AsSecureString
   $a=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($pass);$b=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($confirm)
   try{if([Runtime.InteropServices.Marshal]::PtrToStringBSTR($a) -cne [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)){throw 'Local passwords did not match; invitation was not redeemed.'}}
   finally{[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($a);[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b)}
   $out=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ("MicroRunner\PairedWorkers\"+[Guid]::NewGuid().ToString('N'))
   $result=Invoke-MRPair $inv $pass $out
   Write-Host ("Verified paired Worker: "+$result.Address)
   Write-Host ("Open the saved PFX and verified public CA using your selected browser certificate import: "+$result.Folder)
  }finally{$inv.CA.Dispose();if($null -ne $pass){$pass.Dispose()};if($null -ne $confirm){$confirm.Dispose()}}
 }catch{Write-Error 'Pairing was not completed. Verify the QR, current private Worker address and invitation expiry; no OS trust was imported.';exit 1}
}
