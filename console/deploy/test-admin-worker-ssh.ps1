#requires -Version 7.4
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'admin-worker-ssh.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count){throw ($errors|Out-String)}
$fn=$ast.Find({param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Assert-ProtectedOpenSshKey'},$true)
if(!$fn){throw 'Function missing'}
. ([scriptblock]::Create($fn.Extent.Text))
$ssh=Join-Path $env:WINDIR 'System32\OpenSSH\ssh-keygen.exe'
if(!(Test-Path $ssh)){throw 'Windows ssh-keygen missing'}
$d=Join-Path $env:TEMP ('mr-key-guard-test-'+[Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($d)
try{
 & $ssh -q -t ed25519 -N 'temporary-fixture-only' -f (Join-Path $d 'protected')
 if($LASTEXITCODE -ne 0){throw 'Encrypted fixture generation failed'}
 Assert-ProtectedOpenSshKey (Join-Path $d 'protected')
 & $ssh -q -t ed25519 -N '' -f (Join-Path $d 'unprotected')
 if($LASTEXITCODE -ne 0){throw 'Unencrypted fixture generation failed'}
 try{Assert-ProtectedOpenSshKey (Join-Path $d 'unprotected');throw 'UNEXPECTED_ACCEPT'}catch{if($_.Exception.Message -notlike '*requires a passphrase-protected*'){throw}}
 Write-Output 'WINDOWS_ADMIN_KEY_PASSPHRASE_GUARD_PASS'
}finally{
 foreach($f in @('protected','protected.pub','unprotected','unprotected.pub')){$x=Join-Path $d $f;if(Test-Path -LiteralPath $x){Remove-Item -LiteralPath $x}}
 Remove-Item -LiteralPath $d
}
