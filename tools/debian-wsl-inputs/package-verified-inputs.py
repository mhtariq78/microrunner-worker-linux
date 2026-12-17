import gzip,hashlib,json,pathlib,re,subprocess,tarfile,io
D=pathlib.Path('/mnt/g/MicroRunner-Builds/Debian13-WSL-Portable-Runtime-Review')
base=D/'base/debian-13.8-amd64-rootfs.tar.gz'
meta=D/'base/oci-manifest.json'
config=D/'base/oci-config.json'
A=D/'apt-review'
keys=D/'keying/unpack-keyring/usr/share/keyrings'
manifest='1c2fd3096624441883bc13fd646c376664b3ee8a990fde0f6246e567349512e9'
def digest(f):
    with f.open('rb') as x: return hashlib.file_digest(x,'sha256').hexdigest()
assert digest(meta)==manifest
m=json.loads(meta.read_text())
assert m['layers']==[dict(m['layers'][0])]
assert digest(config)==m['config']['digest'][7:] and config.stat().st_size==m['config']['size']
c=json.loads(config.read_text())
assert c['architecture']=='amd64' and c['os']=='linux'
assert digest(base)==m['layers'][0]['digest'][7:] and base.stat().st_size==m['layers'][0]['size']
with gzip.open(base,'rb') as f:
    h=hashlib.sha256(); n=0
    while b:=f.read(1024*1024):
        n+=len(b); assert n<600_000_000; h.update(b)
assert c['rootfs']['diff_ids']==['sha256:'+h.hexdigest()]
def paragraph(s):
    return dict(tuple(line.split(': ',1)) for line in s.splitlines() if line and not line[0].isspace() and ': ' in line)
expected_keys={
 'debian-archive-trixie-automatic.gpg':'04B54C3CDCA79751B16BC6B5225629DF75B188BD',
 'debian-archive-trixie-stable.gpg':'41587F7DB8C774BCCF131416762F67A0B2C39DE4',
 'debian-archive-trixie-security-automatic.gpg':'5E04A1E3223A19A20706E20F9904613D4CCE68C6'}
for k,fp in expected_keys.items():
    c1=subprocess.check_output(['gpg','--homedir',str(D/'keying/gpg'),'--batch','--show-keys','--with-colons',str(keys/k)],stderr=subprocess.DEVNULL,text=True)
    assert [l.split(':')[9] for l in c1.splitlines() if l.startswith('fpr:')][0]==fp
indices=[]
signed={}
for p in sorted((A/'lists').glob('*_InRelease')):
    name=p.name.removesuffix('_InRelease')
    q=p.with_name(name+'_main_binary-amd64_Packages')
    present=([list(expected_keys)[2]] if 'security' in name else list(expected_keys)[:2])
    v=subprocess.run(['gpgv','--status-fd','1',*sum((['--keyring',str(keys/k)] for k in present),[]),str(p)],capture_output=True,text=True)
    valid=[line.split()[-1] for line in v.stdout.splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
    # APT already authenticated the release; independently require a matching primary fingerprint.
    assert set(valid)&{expected_keys[k] for k in present},p.name
    pub=p.read_text()
    sha=pub.split('\nSHA256:\n',1)[1]
    hsz=[l.split()[:2] for l in sha.splitlines() if l.rstrip().endswith(' main/binary-amd64/Packages')]
    assert len(hsz)==1 and hsz[0]==[digest(q),str(q.stat().st_size)],q.name
    indices.extend([p,q])
    for field in (paragraph(x) for x in q.read_text().split('\n\n')):
        if all(field.get(k) for k in ('Package','Architecture','Version','SHA256','Size','Filename')):
            signed.setdefault((field['Package'],field['Version'],field['Architecture']),set()).add((field['SHA256'],int(field['Size']),field['Filename']))
assert len(indices)==6
plan=A/'install-plan-with-base-updates.txt'
selected=set(re.findall(r'^Inst ([a-z0-9+.-]+)(?::amd64)?(?: \[[^\]]+\])? \(([^ )]+)',plan.read_text(),re.M))
assert len(selected)==67 and not re.search(r'^Remv ',plan.read_text(),re.M)
locks=[]; archives=[]; seen=set(); installed_kib=0
for a in sorted((A/'archives').glob('*.deb')):
    f=paragraph(subprocess.check_output(['dpkg-deb','-f',str(a),'Package','Version','Architecture','Installed-Size'],text=True))
    k=(f['Package'],f['Version'],f['Architecture']); h=digest(a); size=a.stat().st_size
    origin=[path for hh,sz,path in signed[k] if hh==h and sz==size]
    assert origin and k[:2] in selected and k[:2] not in seen,(k,origin)
    seen.add(k[:2]); installed_kib+=int(f['Installed-Size']); archives.append((a,'packages/'+a.name))
    locks.append((*k,a.name,str(size),h,','.join(sorted(set(origin)))))
assert seen==selected
lock=D/'package-lock.tsv'
lock.write_text('package\tversion\tarchitecture\tfile\tbytes\tsha256\tsigned_path\n'+'\n'.join('\t'.join(x) for x in sorted(locks))+'\n')
runner=pathlib.Path('/mnt/g/MicroRunner-Builds/Worker-Linux-Podman-PDF-Diagnostics-Review/review-target/release/microrunner-podman')
assert digest(runner)=='84eb4b07ce4fda84d1a268f01f0c1938d56a7226b46f578b517daf6a2a493a3c'
files=[(base,'base/'+base.name),(meta,'base/oci-manifest.json'),(config,'base/oci-config.json'),(lock,lock.name),(plan,'metadata/install-plan.txt'),(runner,'runner/microrunner-podman'),(D/'ASSEMBLY-REVIEW.md','ASSEMBLY-REVIEW.md'),*archives]
files += [(p,'metadata/'+p.name) for p in indices]+[(keys/k,'keys/'+k) for k in expected_keys]
r={
 'state':'verified_input_bundle_not_assembled_or_installed','architecture':'linux/amd64','base_oci_manifest_sha256':manifest,
 'base_gzip_bytes':base.stat().st_size,'base_uncompressed_tar_bytes':n,
 'runtime_deb_count':len(archives),'runtime_deb_bytes':sum(p.stat().st_size for p,_ in archives),
 'runtime_installed_kib_sum_including_replacements':installed_kib,
 'runner_version':'0.1.4','runner_sha256':digest(runner),'runner_bytes':runner.stat().st_size
}
receipt=D/'verification.json'; receipt.write_text(json.dumps(r,indent=2)+'\n'); files.append((receipt,'verification.json'))
sums=''.join(f'{digest(p)}  {path}\n' for p,path in files).encode()
out=D/'MicroRunner-Debian13-AMD64-WSL-Runtime-Inputs-Review.tar.gz'
stage=out.with_suffix(".unverified")
assert not out.exists()
with tarfile.open(stage,'x:gz',compresslevel=3) as t:
    for p,name in files:
        i=tarfile.TarInfo(name); i.size=p.stat().st_size; i.mode=0o555 if name.startswith("runner/") else 0o444
        with p.open('rb') as f: t.addfile(i,f)
    i=tarfile.TarInfo('SHA256SUMS'); i.size=len(sums); i.mode=0o444; t.addfile(i,io.BytesIO(sums))
with tarfile.open(stage,'r:gz') as t:
    assert t.extractfile('SHA256SUMS').read()==sums
    assert len(t.getmembers())==len(files)+1 and all(x.isfile() for x in t)
    for h,p in (l.split('  ',1) for l in sums.decode().splitlines()):
        assert hashlib.file_digest(t.extractfile(p),'sha256').hexdigest()==h,p
stage.rename(out)
print(json.dumps(r))
print('VERIFIED_BUNDLE_BYTES',out.stat().st_size)
print('VERIFIED_BUNDLE_SHA256',digest(out))
