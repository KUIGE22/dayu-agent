"""仅owned workspace合成FS候选测试；不构造来源/部署或Host资格。"""
from __future__ import annotations

from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from hashlib import sha256
import errno
import json
import os
from pathlib import Path
import tempfile
from typing import Iterator, Literal
from uuid import UUID

import pytest
from internal import o20_f_ipc_codec as c
from internal import o20_f_record_store as s
import s0b_validation_controller as h

PARENT = c.BusinessParentV1(UUID(int=1),UUID(int=2),UUID(int=3),17,bytes(range(32)))
F_BYTES=b'synthetic-unqualified-F'
H='01'*32

def ref(role: str, index: int = 0) -> c.JsonMap:
    """参数为合成角色与索引；返回独立JSON夹具；无异常。"""
    return {'role': role, 'index': index}

def mapping(value: c.JsonValue) -> c.JsonMap:
    """参数为测试JSON；返回已断言字典；错误形状使测试失败。"""
    assert isinstance(value, dict)
    return value

def array(value: c.JsonValue) -> list[c.JsonValue]:
    """参数为测试JSON；返回已断言列表；错误形状使测试失败。"""
    assert isinstance(value, list)
    return value

def canonical(value: c.JsonValue) -> bytes:
    """参数为合成JSON；返回独立canonical bytes；非法值沿用JSON异常。"""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')

def origin_document(host_count: int = 2, history_count: int = 2) -> c.JsonMap:
    """参数为声明多件数；返回完整synthetic元数据；不提供任何真实来源证据。"""
    registration: c.JsonMap = {
        'installation_id': str(UUID(int=4)), 'ledger_id': str(UUID(int=5)), 'admission_id': str(UUID(int=6)),
        'generation': 1, 'previous_id': None, 'bootstrap_sha256': H,
        'install_item': ref('INSTALL_LEDGER'), 'admission_item': ref('ADMISSION'), 'grant_item': ref('JOB_GRANT'),
        'bootstrap_item': ref('ADMISSION_BOOTSTRAP'), 'delivery_item': ref('AUTHENTICATED_DELIVERY'),
        'host_install_items': [ref('HOST_INSTALL', i) for i in range(host_count)],
        'history_items': [ref('HISTORY_CLOSURE', i) for i in range(history_count)],
    }
    refs = [ref(role) for role in ('INSTALL_LEDGER', 'ADMISSION', 'JOB_GRANT', 'ADMISSION_BOOTSTRAP', 'AUTHENTICATED_DELIVERY')]
    refs += [ref('DEFINER_WRAPPER', i) for i in (1, 2, 3)]
    refs += [ref('HOST_INSTALL', i) for i in range(host_count)]
    refs += [ref('HISTORY_CLOSURE', i) for i in range(history_count)]
    refs.sort(key=lambda r: (str(r['role']), int(str(r['index']))))
    items: list[c.JsonValue] = [dict(r, byte_count=1, raw_sha256=H) for r in refs]
    operations = ['ADMIN_INITIALIZE_OR_VERIFY_V3', 'ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1',
                  'ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1']
    definitions: list[c.JsonValue] = [
        {'segment_id': 1, 'ordinal': i, 'receipt_sha256': H, 'operation_id': op, 'post_M': H,
         'wrapper_item': ref('DEFINER_WRAPPER', i)} for i, op in enumerate(operations, 1)]
    scope: c.JsonMap = {
        'scope_sha256': H, 'slot_sha256': H, 'database_observation_sha256': H, 'fence_device': 17,
        'fence_inode': 41, 'schema_user_version': 1, 'catalog_sha256': H, 'activation_manifest_sha256': H,
        'transform_bitmap': 3, 'defining_segment_id': 1, 'defining_ordinal': 3, 'defining_sha256': H,
    }
    no_io: c.JsonMap = {'source': 'SEALED', 'segment_id': 1, 'segment_receipt_ordinal': 4,
                        'ordinal': 4, 'receipt_sha256': H}
    send: c.JsonMap = {'source': 'LIVE', 'segment_id': 2, 'segment_receipt_ordinal': 1,
                       'ordinal': 5, 'receipt_sha256': H}
    return {'schema_name': 'DAYU_O20_F_ORIGIN_ARCHIVE_V1', 'schema_version': 1,
        'parent': {'tenant_id': str(PARENT.tenant_id), 'job_run_id': str(PARENT.job_run_id),
                   'invocation_id': str(PARENT.invocation_id), 'invocation_version': PARENT.invocation_version,
                   'intent_sha256': PARENT.intent_sha256.hex()},
        'f_identity': {'byte_count': len(F_BYTES), 'transport_sha256': sha256(F_BYTES).hexdigest()},
        'registration': registration, 'scope_observation': scope, 'definition': definitions,
        'capture_heads': {'observed_writer_epoch': 7, 'observed_chain_head_sha256': H, 'observed_archive_root_sha256': H},
        'a0_locators': {'no_io': no_io, 'send': send}, 'items': items}



def bundle(raw: bytes = b'x') -> s.OriginBundleCandidateV1:
    """参数为合成材料原文；返回完整12项相干包；不认证G1/G2或改原F。"""
    document=origin_document()
    for value in array(document['items']):
        mapping(value)['raw_sha256']=sha256(raw).hexdigest();mapping(value)['byte_count']=len(raw)
    mapping(document['registration'])['bootstrap_sha256']=sha256(raw).hexdigest()
    manifest=c.decode_origin_manifest_v1(canonical(document))
    return s.OriginBundleCandidateV1(manifest.canonical_bytes,tuple(s.OriginItemBytesV1(i.ref.role,i.ref.index,raw) for i in manifest.items))


@pytest.fixture
def owned_root() -> Iterator[tuple[Path,int]]:
    """无参数；先独立记录新0700路径/stat/无ACL再yield rootFD；保留全部fixture，无清理。"""
    path=Path(tempfile.mkdtemp(prefix='dayu-o20-f-s0b-lbdz1f9t-',dir='/Users/wsk/workspace'))
    info=path.lstat();assert info.st_uid==os.getuid() and info.st_gid==20 and (info.st_mode&0o777)==0o700
    evidence=h.WORK/path.name;evidence.mkdir(mode=0o700)
    result=h.execute(h.ToolCommand('acl',['/bin/ls','-lde',str(path)]),evidence,{'PATH':'/usr/bin:/bin','LC_ALL':'C'})
    assert result['wait_rc']==0
    raw=(evidence/'acl.stdout').read_bytes();lines=raw.decode().splitlines()
    assert len(lines)==1, 'fixture ACL setup refused; no children before this check'
    receipt={'actual_pytest_PID':os.getpid(),'pytest_case':os.environ['PYTEST_CURRENT_TEST'],
        'coverage_file':os.environ['COVERAGE_FILE'],'path':str(path),'stat9':[info.st_dev,info.st_ino,info.st_uid,info.st_gid,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns],
        'extended_allow':0,'deny':0,'ACL_raw':result,'qualified_Linux_or_source':False}
    h.seal_bytes(evidence/'fixture-before-use.json',(json.dumps(receipt,indent=2)+'\n').encode())
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    held=os.fstat(fd)
    assert (held.st_dev,held.st_ino,held.st_uid,held.st_gid,held.st_mode)==(info.st_dev,info.st_ino,info.st_uid,info.st_gid,info.st_mode)
    try: yield path,fd
    finally: os.close(fd)


def slot(root: Path) -> Path:
    """参数为自有root；返回固定K路径；不打开/创建任何路径。"""
    return root/PARENT.tenant_id.hex/PARENT.invocation_id.hex/str(PARENT.invocation_version)/PARENT.intent_sha256.hex()


def test_full_put_replay_readonly_unknown(owned_root: tuple[Path,int], monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为自有root/替身；完整12项真实FS、幂等自身屏障与只读零写验证，错误断言失败。"""
    root,fd=owned_root;origin=bundle()
    first=s.store_candidate_once_v1(fd,PARENT,F_BYTES,origin)
    assert first.disposition is c.PublicationDisposition.CREATED_CANDIDATE_DURABLE
    second=s.store_candidate_once_v1(fd,PARENT,F_BYTES,origin)
    assert second.disposition is c.PublicationDisposition.EQUAL_CANDIDATE_DURABLE
    assert (slot(root)/'proof.f').read_bytes()==F_BYTES
    def forbid(*args: int, **kwargs: int) -> None:
        """参数为不应调用的写系统函数；抛断言，不以静默成功掩盖只读写入。"""
        raise AssertionError((args,kwargs))
    for name in ['fsync','mkdir','unlink','link','write','fchmod']:
        monkeypatch.setattr(s.os,name,forbid)
    observed=s.read_candidate_v1(fd,PARENT)
    assert observed.historical_completion=='UNKNOWN' and observed.bytes_observation=='COMPLETE_BYTES_OBSERVED'
    assert len(observed.read_facts)==14 and observed.origin_manifest_bytes==origin.manifest_bytes
    assert all(f.open1==f.open2 for f in observed.read_facts)


@pytest.mark.parametrize('raw',[b'',b'x'*65537])
def test_empty_and_multichunk_items(owned_root: tuple[Path,int],raw: bytes) -> None:
    """参数为零长/跨chunk材料；返回空；完整真实FS读回有界且无截尾。"""
    _,fd=owned_root;s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle(raw));assert len(s.read_candidate_v1(fd,PARENT).read_facts)==14


@pytest.mark.parametrize('case',['F','origin','job','item'])
def test_conflict_and_input_bundle_reject(owned_root: tuple[Path,int],case: str) -> None:
    """参数为冲突变体；返回空；同K首件原bytes保持，不另开job槽或补原件。"""
    root,fd=owned_root;original=bundle();s.store_candidate_once_v1(fd,PARENT,F_BYTES,original)
    if case=='origin': candidate=bundle(b'z');f=F_BYTES;parent=PARENT
    elif case=='job':
        doc: c.JsonMap=json.loads(original.manifest_bytes);doc['parent']=dict(mapping(doc['parent']),job_run_id=str(UUID(int=99)))
        candidate=s.OriginBundleCandidateV1(canonical(doc),original.items);f=F_BYTES;parent=replace(PARENT,job_run_id=UUID(int=99))
    elif case=='item': candidate=replace(original,items=original.items[:-1]);f=F_BYTES;parent=PARENT
    else:
        f=b'other';parent=PARENT;doc_f: c.JsonMap=json.loads(original.manifest_bytes)
        doc_f['f_identity']={'byte_count':len(f),'transport_sha256':sha256(f).hexdigest()}
        candidate=s.OriginBundleCandidateV1(canonical(doc_f),original.items)
    with pytest.raises(s.CandidateReadErrorV1) as caught: s.store_candidate_once_v1(fd,parent,f,candidate)
    if case!='item': assert caught.value.reason is c.ErrorReason.CONFLICT
    assert (slot(root)/'proof.f').read_bytes()==F_BYTES and (slot(root)/'origin.json').read_bytes()==original.manifest_bytes


@pytest.mark.parametrize('case',['missing','partial','symlink','hardlink','filemode','dirmode','foreign','extra-item','missing-item','bad-origin','item-bytes','parent','retained','foreign-temp','temp-symlink'])
def test_read_classification_namespace_and_retained_temps(owned_root: tuple[Path,int],case: str) -> None:
    """参数为命名/权限/缺件变体；返回空；拒坏包，保留合法temp且不读取其内容。"""
    root,fd=owned_root;origin=bundle()
    if case=='missing':
        with pytest.raises(s.CandidateReadErrorV1) as error: s.read_candidate_v1(fd,PARENT)
        assert error.value.reason is c.ErrorReason.MISSING;return
    s.store_candidate_once_v1(fd,PARENT,F_BYTES,origin);leaf=slot(root);proof=leaf/'proof.f';items=leaf/'items'
    first=items/(origin.items[0].role.value+'-000000.raw')
    if case=='partial': proof.unlink()
    elif case=='symlink': proof.unlink();proof.symlink_to('origin.json')
    elif case=='hardlink': os.link(proof,leaf/('.proof.f.tmp-'+'a'*32))
    elif case=='filemode': proof.chmod(0o600)
    elif case=='dirmode': items.chmod(0o755)
    elif case=='foreign': (leaf/'foreign').write_bytes(b'foreign')
    elif case=='extra-item': (items/'HOST_INSTALL-000002.raw').write_bytes(b'x');(items/'HOST_INSTALL-000002.raw').chmod(0o400)
    elif case=='missing-item': first.unlink()
    elif case=='bad-origin': (leaf/'origin.json').chmod(0o600);(leaf/'origin.json').write_bytes(b'{}');(leaf/'origin.json').chmod(0o400)
    elif case=='item-bytes': first.chmod(0o600);first.write_bytes(b'z');first.chmod(0o400)
    elif case=='retained':
        temp=leaf/('.proof.f.tmp-'+'b'*32);temp.write_bytes(b'not a source');temp.chmod(0o600)
        assert s.read_candidate_v1(fd,PARENT).historical_completion=='UNKNOWN';assert temp.read_bytes()==b'not a source';return
    elif case=='foreign-temp': (leaf/'.arbitrary.tmp-eeee').write_bytes(b'bad')
    elif case=='temp-symlink': (leaf/('.proof.f.tmp-'+'b'*32)).symlink_to('proof.f')
    parent=replace(PARENT,job_run_id=UUID(int=77)) if case=='parent' else PARENT
    with pytest.raises(s.CandidateReadErrorV1): s.read_candidate_v1(fd,parent)
    if case=='partial':
        with pytest.raises(s.CandidateReadErrorV1): s.store_candidate_once_v1(fd,PARENT,F_BYTES,origin)
        assert not proof.exists()


@pytest.mark.parametrize('call',['write','fsync','link','unlink','read','close'])
def test_actual_io_failure_preserves_primary_and_partial(owned_root: tuple[Path,int],monkeypatch: pytest.MonkeyPatch,call: str) -> None:
    """参数为注错系统调用；返回空；原首错对象保留、无DURABLE且不清理失败现场。"""
    root,fd=owned_root;primary=OSError(errno.EIO,call)
    def write(target: int,raw: bytes) -> int:
        """参数为真实新FD/bytes；抛原EIO；无虚假写入成功。"""
        assert target>=0 and raw;raise primary
    def sync(target: int) -> None:
        """参数为真实FD；抛原EIO；无屏障成功。"""
        assert target>=0;raise primary
    def link(src: str,dst: str,*,src_dir_fd: int,dst_dir_fd: int,follow_symlinks: bool) -> None:
        """参数为有限link形状；抛原EIO，不实际建立final。"""
        assert src and dst and src_dir_fd>=0 and dst_dir_fd>=0 and not follow_symlinks;raise primary
    def unlink(name: str,*,dir_fd: int) -> None:
        """参数为当前自有temp/父FD；抛原EIO，保留证据名。"""
        assert name and dir_fd>=0;raise primary
    def read(target: int,count: int) -> bytes:
        """参数为真实FD/cap；抛原EIO，无伪造readback。"""
        assert target>=0 and count>0;raise primary
    real_close=os.close
    def close(target: int) -> None:
        """参数为ownedFD；真实关闭后抛原EIO，避免测试泄漏资源。"""
        real_close(target);raise primary
    with monkeypatch.context() as patch:
        if call=='write': patch.setattr(s.os,'write',write)
        elif call=='fsync': patch.setattr(s.os,'fsync',sync)
        elif call=='link': patch.setattr(s.os,'link',link)
        elif call=='unlink': patch.setattr(s.os,'unlink',unlink)
        elif call=='read': patch.setattr(s.os,'read',read)
        else: patch.setattr(s.os,'close',close)
        with pytest.raises(s.CandidateReadErrorV1) as caught: s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle())
        assert caught.value.primary.error is primary
        if call=='write':
            assert caught.value.primary.relative_name.startswith('.ADMISSION-000000.raw.tmp-')
            assert (slot(root)/'items'/caught.value.primary.relative_name).exists()


@pytest.mark.parametrize('case',['zero','short','corrupt','both-missing','root-foreign','zero-uuid','invalid-item','invalid-temp','wrong-uid'])
def test_additional_real_boundaries(owned_root: tuple[Path,int],monkeypatch: pytest.MonkeyPatch,case: str) -> None:
    """参数为实际FS边界；返回空；零写/坏命名拒绝，短写继续直到全量，不修原件。"""
    root,fd=owned_root
    original=os.write
    def write(target: int,raw: bytes) -> int:
        """参数为当前payload FD/bytes；有限短写/零写/同长篡改；原系统错误透传。"""
        if case=='zero': return 0
        if case=='short': return original(target,raw[:max(1,len(raw)//2)])
        return original(target,b'z'*len(raw))
    if case in ('zero','short','corrupt'):
        with monkeypatch.context() as patch:
            patch.setattr(s.os,'write',write)
            if case=='short': s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle())
            else:
                with pytest.raises(s.CandidateReadErrorV1): s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle())
        if case!='short': assert not (slot(root)/'origin.json').exists()
        return
    if case in ('root-foreign','zero-uuid'):
        (root/('bad' if case=='root-foreign' else '0'*32)).mkdir(mode=0o700)
    elif case=='both-missing': slot(root).mkdir(parents=True,mode=0o700)
    elif case=='wrong-uid':
        def uid() -> int:
            """无参数；返回明确错误expected UID；不更改文件实际owner。"""
            return 99999
        with monkeypatch.context() as patch:
            patch.setattr(s.os,'getuid',uid)
            with pytest.raises(s.CandidateReadErrorV1): s.read_candidate_v1(fd,PARENT)
        return
    else:
        s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle());items=slot(root)/'items'
        name='HOST_INSTALL-000256.raw' if case=='invalid-item' else '.UNKNOWN-000000.raw.tmp-'+'a'*32
        target=items/name;target.write_bytes(b'x');target.chmod(0o400)
    with pytest.raises(s.CandidateReadErrorV1): s.read_candidate_v1(fd,PARENT)


@pytest.mark.parametrize('window',['after-link','after-unlink'])
def test_proof_last_barrier_failure_is_not_durable(owned_root: tuple[Path,int],monkeypatch: pytest.MonkeyPatch,window: str) -> None:
    """参数为proof发布窗口；返回空；失败不返DURABLE，完整nlink1只读仍UNKNOWN，不清失败现场。"""
    root,fd=owned_root;real_link=os.link;real_unlink=os.unlink;real_sync=os.fsync
    phase='before';primary=OSError(errno.EIO,window)
    def link(src: str,dst: str,*,src_dir_fd: int,dst_dir_fd: int,follow_symlinks: bool) -> None:
        """参数为真实有限link；成功后记proof窗口；原系统错误透传。"""
        nonlocal phase
        real_link(src,dst,src_dir_fd=src_dir_fd,dst_dir_fd=dst_dir_fd,follow_symlinks=follow_symlinks)
        if dst=='proof.f': phase='after-link'
    def unlink(name: str,*,dir_fd: int) -> None:
        """参数为真实自有temp；成功后记proof unlink窗口；不删除任何旧证据。"""
        nonlocal phase
        real_unlink(name,dir_fd=dir_fd)
        if name.startswith('.proof.f.tmp-'): phase='after-unlink'
    def sync(target: int) -> None:
        """参数为真实FD；指定窗口精确抛原EIO；其余真实屏障透传。"""
        if phase==window: raise primary
        real_sync(target)
    with monkeypatch.context() as patch:
        patch.setattr(s.os,'link',link);patch.setattr(s.os,'unlink',unlink);patch.setattr(s.os,'fsync',sync)
        with pytest.raises(s.CandidateReadErrorV1) as caught: s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle())
        assert caught.value.primary.error is primary
    if window=='after-unlink': assert s.read_candidate_v1(fd,PARENT).historical_completion=='UNKNOWN'
    else:
        assert (slot(root)/'proof.f').stat().st_nlink==2
        with pytest.raises(s.CandidateReadErrorV1) as observed: s.read_candidate_v1(fd,PARENT)
        assert observed.value.reason is c.ErrorReason.INCOMPLETE


def test_primary_file_sync_and_all_directory_closers(owned_root: tuple[Path,int],monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为自有root/替身；EIO首错、ENOSPC文件close、各目录EBADF独立有序且FD全收敛。"""
    _,fd=owned_root;primary=OSError(errno.EIO,'file-sync');secondary=OSError(errno.ENOSPC,'file-close');last=OSError(errno.EBADF,'dir-close')
    real_sync=os.fsync;real_close=os.close;closed: list[int]=[]
    def sync(target: int) -> None:
        """参数为真实FD；仅regular文件同步抛EIO；目录屏障正常执行。"""
        if (os.fstat(target).st_mode&0o170000)==0o100000: raise primary
        real_sync(target)
    def close(target: int) -> None:
        """参数为owned FD；真实关闭后按类型抛错误；记录每次尝试不泄漏。"""
        mode=os.fstat(target).st_mode;closed.append(target);real_close(target)
        raise secondary if (mode&0o170000)==0o100000 else last
    with monkeypatch.context() as patch:
        patch.setattr(s.os,'fsync',sync);patch.setattr(s.os,'close',close)
        with pytest.raises(s.CandidateReadErrorV1) as caught: s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle())
        assert caught.value.primary.error is primary
        assert caught.value.secondary[0].error is secondary
        assert all(e.error is last for e in caught.value.secondary[1:])
        assert len(closed)==7 and len(set(closed))==7 and fd not in closed


@pytest.mark.parametrize('same',[True,False])
def test_two_owned_competing_puts_never_replace_first_bundle(owned_root: tuple[Path,int],same: bool) -> None:
    """参数为同/异来源竞争；返回空；真实两线程仅自有root，首件不替换，失败保守且不重试。"""
    _,fd=owned_root;barrier=Barrier(2)
    candidates=(bundle(),bundle() if same else bundle(b'z'))
    def attempt(origin: s.OriginBundleCandidateV1) -> c.OpaqueStoredCandidateV1 | s.CandidateReadErrorV1:
        """参数为候选包；同步起跑后只调用一次put；返回原成功/有界失败，不重试。"""
        barrier.wait()
        try: return s.store_candidate_once_v1(fd,PARENT,F_BYTES,origin)
        except s.CandidateReadErrorV1 as error: return error
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures=[executor.submit(attempt,origin) for origin in candidates]
        results=[future.result() for future in futures]
    successes=[value for value in results if isinstance(value,c.OpaqueStoredCandidateV1)]
    assert successes
    observed=s.read_candidate_v1(fd,PARENT)
    assert observed.origin_manifest_bytes in {origin.manifest_bytes for origin in candidates}
    assert all(value.origin_sha256==observed.origin_sha256 for value in successes)
    assert all(isinstance(value,(c.OpaqueStoredCandidateV1,s.CandidateReadErrorV1)) for value in results)
    if not same: assert len(successes)==1


def test_readonly_parent_name_drift_rejects_without_repair(owned_root: tuple[Path,int],monkeypatch: pytest.MonkeyPatch) -> None:
    """参数为自有root/替身；读取期间真实移动K目录必须拒绝，保全新旧现场不修复。"""
    root,fd=owned_root;s.store_candidate_once_v1(fd,PARENT,F_BYTES,bundle());leaf=slot(root)
    renamed=leaf.with_name('f'*64 if leaf.name!='f'*64 else 'e'*64);real_read=os.read;moved=False
    def read(target: int,count: int) -> bytes:
        """参数为真实FD/cap；首次读后移动本fixture目录；其余读取错误透传。"""
        nonlocal moved
        raw=real_read(target,count)
        if not moved:
            leaf.rename(renamed);moved=True
        return raw
    with monkeypatch.context() as patch:
        patch.setattr(s.os,'read',read)
        with pytest.raises(s.CandidateReadErrorV1) as caught: s.read_candidate_v1(fd,PARENT)
        assert caught.value.reason is c.ErrorReason.SOURCE_INTEGRITY
    assert renamed.exists() and not leaf.exists()


@pytest.mark.parametrize('size',[0,1,271796,271797])
def test_real_F_payload_exact_cap(owned_root: tuple[Path,int],size: int) -> None:
    """参数为真实F边界长度；有效上界逐字双open，非法原包不创建任何K。"""
    root,fd=owned_root;original=bundle();f=b'f'*size;document: c.JsonMap=json.loads(original.manifest_bytes)
    document['f_identity']={'byte_count':size,'transport_sha256':sha256(f).hexdigest()}
    candidate=replace(original,manifest_bytes=canonical(document))
    if size in (0,271797):
        with pytest.raises(s.CandidateReadErrorV1): s.store_candidate_once_v1(fd,PARENT,f,candidate)
        assert list(root.iterdir())==[]
    else:
        s.store_candidate_once_v1(fd,PARENT,f,candidate);assert s.read_candidate_v1(fd,PARENT).f_bytes==f


def test_readonly_late_file_identity_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """已读材料在返回前发生身份漂移时拒绝。"""
    root = tmp_path / "o20-root"
    root.mkdir(mode=0o700)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        s.store_candidate_once_v1(fd, PARENT, F_BYTES, bundle())
        observed = s.read_candidate_v1(fd, PARENT)
        origin = slot(root) / "origin.json"
        before = origin.stat()
        parent_before = origin.parent.stat()
        read = s._twice

        def read_and_change_origin(
            operation: s._Operation, directory: int, name: str, maximum: int,
            kind: Literal["ORIGIN", "ITEM", "PROOF"], ref: c.ItemRefV1 | None = None,
        ) -> tuple[bytes, c.CandidateFileReadFactsV1]:
            result = read(operation, directory, name, maximum, kind, ref)
            if kind == "PROOF":
                os.utime(origin, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000))
            return result

        monkeypatch.setattr(s, "_twice", read_and_change_origin)
        with pytest.raises(s.CandidateReadErrorV1) as caught:
            s.read_candidate_v1(fd, PARENT)
        assert caught.value.reason is c.ErrorReason.SOURCE_INTEGRITY
        assert caught.value.primary.relative_name == "origin.json"
        assert origin.parent.stat().st_mtime_ns == parent_before.st_mtime_ns
        assert origin.read_bytes() == observed.origin_manifest_bytes
    finally:
        os.close(fd)
