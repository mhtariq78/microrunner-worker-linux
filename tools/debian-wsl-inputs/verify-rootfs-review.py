"""Audit a staged amd64 filesystem archive without extracting it."""
import hashlib, pathlib, posixpath, re, sys, tarfile
path=pathlib.Path(sys.argv[1])
phase=sys.argv[2]
def clean(n):
    assert n=='.' or not n.startswith('/'),n
    p=n.removeprefix('./').rstrip('/')
    assert '\\' not in p and all(x not in ('','..','.') for x in p.split('/')) or p in ('','.'),n
    return p
def resolve_link(name,target):
    assert target and '\\' not in target and '\x00' not in target,(name,target)
    if target.startswith('/'): stack=[]
    else: stack=name.split('/')[:-1]
    for p in target.split('/'):
        if p in ('','.'): continue
        if p=='..':
            assert stack,(name,target)
            stack.pop()
        else: stack.append(p)
    p='/'.join(stack)
    assert not (p=='mnt' or p.startswith('mnt/')) and not p.startswith('tmp/mr-bundle'),(name,target)
    return p
with tarfile.open(path,'r:*') as t:
    entries={}
    for m in t.getmembers():
        p=clean(m.name)
        assert p not in entries and (m.isfile() or m.isdir() or m.issym() or m.islnk()),(p,m.type)
        entries[p]=m
    def check_parent(p):
        for i in range(1,len(p.split('/'))):
            left='/'.join(p.split('/')[:i]); anc=entries.get(left)
            assert not anc or anc.isdir(),(p,left)
    for p,m in entries.items():
        check_parent(p)
        if m.issym(): resolve_link(p,m.linkname)
        if m.islnk():
            q=clean(m.linkname)
            assert q in entries and entries[q].isfile() and not entries[q].islnk(),(p,q)
            check_parent(q)
    def raw(p):
        assert p in entries and entries[p].isfile(),p
        return t.extractfile(entries[p]).read()
    if phase=='base':
        assert entries['usr/bin/setpriv'].isfile()
        print('DEBIAN_BASE_SAFE_MEMBER_PATHS',len(entries))
    else:
        assert phase=='assembled'
        def mode(p,uid,gid,permissions,kind=lambda m:m.isfile()):
            m=entries[p];assert kind(m) and (m.uid,m.gid,m.mode)==(uid,gid,permissions),(p,m.uid,m.gid,m.mode)
        mode('home/mrjob',10001,10001,0o700,lambda m:m.isdir())
        mode('usr/bin/newuidmap',0,0,0o4755)
        mode('usr/bin/newgidmap',0,0,0o4755)
        mode('usr/local/libexec/microrunner-podman',0,0,0o555)
        assert hashlib.sha256(raw('usr/local/libexec/microrunner-podman')).hexdigest()=='84eb4b07ce4fda84d1a268f01f0c1938d56a7226b46f578b517daf6a2a493a3c'
        raw('usr/lib/systemd/systemd')
        for p in ('etc/subuid','etc/subgid'):
            assert raw(p).strip()==b'mrjob:100000:65536',p
        for user in (b'root',b'mrjob'):
            line,*_= [l for l in raw('etc/shadow').splitlines() if l.startswith(user+b':')]
            assert line.split(b':')[1].startswith((b'!',b'*')),user
        lines=raw('etc/passwd').splitlines()
        assert any(l.startswith(b'mrjob:x:10001:10001:') and l.endswith(b':/home/mrjob:/usr/sbin/nologin') for l in lines)
        for p in entries:
            assert not re.search(r'(^|/)(id_(rsa|ed25519)|authorized_keys|ssh_host_[^/]+|customer-token|enrollment-token|\\.bash_history)$',p),p
            assert not p.startswith(('tmp/mr-packages/','run/microrunner', 'root/.ssh/','home/mrjob/.ssh/')),p
        assert raw('etc/machine-id')==b''
        assert b'systemd=true' in raw('etc/wsl.conf') and b'appendWindowsPath=false' in raw('etc/wsl.conf')
        unit=raw('etc/systemd/system/microrunner-local-probe.service')
        assert b'Delegate=cpu memory pids' in unit and b'ExecStart=/usr/local/libexec/microrunner-podman probe' in unit
        assert not any('wants/microrunner-local-probe.service' in n for n in entries)
        for scope in ('system','user'):
            for service in ('podman.socket','podman.service','podman-auto-update.timer','podman-auto-update.service'):
                p=f'etc/systemd/{scope}/{service}'
                assert entries[p].issym() and entries[p].linkname=='/dev/null',p
        for scope,units in {
            'system':('netavark-dhcp-proxy.socket','netavark-dhcp-proxy.service','netavark-firewalld-reload.service','systemd-networkd.service','systemd-networkd.socket'),
            'user':('gpg-agent.socket','gpg-agent-ssh.socket','gpg-agent-extra.socket','gpg-agent-browser.socket','keyboxd.socket','dirmngr.socket')
        }.items():
            for unit in units:
                p=f'etc/systemd/{scope}/{unit}'
                assert entries[p].issym() and entries[p].linkname=='/dev/null',p
                if unit.startswith(('netavark-','gpg-agent','keyboxd','dirmngr')):
                    assert not any(n.endswith('/'+unit) and '.wants/' in n for n in entries),unit
        assert 'usr/sbin/sshd' not in entries
        print('DEBIAN_AMD64_ROOTFS_OWNERSHIP_SUBIDS_AND_LISTENER_MASKS_OK',len(entries))
