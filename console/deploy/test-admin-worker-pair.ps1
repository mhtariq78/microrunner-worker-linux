#requires -Version 7.4
param([Parameter(Mandatory)][string]$DecoderPath)
$ErrorActionPreference='Stop'
$verifiedDecoder=$DecoderPath
. (Join-Path $PSScriptRoot 'admin-worker-pair.ps1') -QrFile 'fixture-not-read' -DecoderPath $verifiedDecoder
if((Get-FileHash -LiteralPath $DecoderPath -Algorithm SHA256).Hash -ne '0AAD7A70AD42A48D74F75204A9DCF05A94BB1ED66C0824F49D6F8BD08FEFB127'){throw 'Fixture decoder mismatch'}
Add-Type -Path $DecoderPath
$key=[Security.Cryptography.ECDsa]::Create([Security.Cryptography.ECCurve+NamedCurves]::nistP256)
$req=[Security.Cryptography.X509Certificates.CertificateRequest]::new([Security.Cryptography.X509Certificates.X500DistinguishedName]::new('CN=Disposable QR fixture'),$key,[Security.Cryptography.HashAlgorithmName]::SHA256)
$req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]::new($true,$true,0,$true))
$req.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509KeyUsageExtension]::new([Security.Cryptography.X509Certificates.X509KeyUsageFlags]::KeyCertSign,$true))
$ca=$req.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-1),[DateTimeOffset]::UtcNow.AddHours(1))
$body=@('MRPAIR1',('a'*32),'127.0.0.1','18800',([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()+240).ToString(),('B'*43),([Convert]::ToBase64String($ca.RawData).TrimEnd('=').Replace('+','-').Replace('/','_'))) -join [char]10
$writer=[ZXing.BarcodeWriterPixelData]::new();$writer.Format=[ZXing.BarcodeFormat]::QR_CODE;$writer.Options.Width=720;$writer.Options.Height=720;$writer.Options.Margin=4
$pix=$writer.Write($body)
$bmp=[Drawing.Bitmap]::new($pix.Width,$pix.Height,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
$rect=[Drawing.Rectangle]::new(0,0,$pix.Width,$pix.Height);$lock=$bmp.LockBits($rect,[Drawing.Imaging.ImageLockMode]::WriteOnly,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
try{[Runtime.InteropServices.Marshal]::Copy($pix.Pixels,0,$lock.Scan0,$pix.Pixels.Length)}finally{$bmp.UnlockBits($lock)}
$out=Join-Path $env:TEMP ('mr-qr-fixture-'+[Guid]::NewGuid()+'.png')
try{
 $bmp.Save($out,[Drawing.Imaging.ImageFormat]::Png)
 $text=Read-MRPairImage $out $DecoderPath
 if($text -cne $body){throw 'QR screenshot decode mismatch'}
 $inv=ConvertFrom-MRPairInvitation $text
 if($inv.Address -ne '127.0.0.1' -or $inv.Worker -ne ('a'*32)){throw 'Invitation parse mismatch'}
 $inv.CA.Dispose()
 try{ConvertFrom-MRPairInvitation ($text.Replace('127.0.0.1','8.8.8.8'))|Out-Null;throw 'Public address accepted'}catch{if($_.Exception.Message -eq 'Public address accepted'){throw}}
 'WINDOWS_QR_SCREENSHOT_AND_PRIVATE_CA_PASS'
}finally{$bmp.Dispose();$ca.Dispose();$key.Dispose();if(Test-Path -LiteralPath $out){Remove-Item -LiteralPath $out}}
