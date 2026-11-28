"""仅合成内存候选测试；PYTHONPATH直接指定纯模块，避免Service包启动装配。"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from uuid import UUID

import pytest
import o20_f_ipc_codec as c

PARENT = c.BusinessParentV1(UUID(int=1), UUID(int=2), UUID(int=3), (1 << 53) + 17, bytes(range(32)))
REQUEST_ID = UUID(int=9)
F_BYTES = b'synthetic-unqualified-F'
H = '01' * 32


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


def raw_frame(kind: int, payload: bytes, request_id: UUID = REQUEST_ID) -> bytes:
    """参数为合成kind/载荷/ID；返回独立手写frame；无实际传输。"""
    return b'DO20FIPC' + bytes((1, kind)) + request_id.bytes + len(payload).to_bytes(4, 'big') + payload


def parent_wire() -> bytes:
    """无参数；返回独立手写88B父键；无异常。"""
    return (PARENT.tenant_id.bytes + PARENT.job_run_id.bytes + PARENT.invocation_id.bytes
            + PARENT.invocation_version.to_bytes(8, 'big') + PARENT.intent_sha256)


def load_response() -> c.LoadCandidateResponseV1:
    """无参数；返回未认证的完整合成观察；不调用存储或来源验证。"""
    raw = canonical(origin_document())
    return c.LoadCandidateResponseV1(REQUEST_ID, PARENT, F_BYTES, raw, sha256(F_BYTES).digest(), sha256(raw).digest())


@pytest.mark.parametrize('size', [1, len(F_BYTES), 271796])
def test_request_independent_wire_roundtrip_and_f_unchanged(size: int) -> None:
    """参数为边界长度；返回空；帧/父键/F原bytes不吻合时断言失败。"""
    f = b'x' * size
    expected = raw_frame(1, parent_wire() + size.to_bytes(4, 'big') + f)
    request = c.PutCandidateRequestV1(REQUEST_ID, PARENT, f)
    assert c.encode_request_frame_v1(request) == expected
    assert c.decode_request_frame_v1(expected) == request
    load = c.LoadHistoryRequestV1(REQUEST_ID, PARENT)
    assert c.decode_request_frame_v1(raw_frame(2, parent_wire())) == load
    assert c.encode_request_frame_v1(load) == raw_frame(2, parent_wire())
    assert len(parent_wire()) == 88 and len(expected) == 30 + 92 + size


def test_every_request_truncation_and_second_frame_rejected() -> None:
    """无参数；返回空；每个截断位置或额外frame均须拒绝。"""
    frame = raw_frame(1, parent_wire() + len(F_BYTES).to_bytes(4, 'big') + F_BYTES)
    for cut in range(len(frame)):
        with pytest.raises(c.CandidateCodecError):
            c.decode_request_frame_v1(frame[:cut])
    for extra in (b'\0', frame):
        with pytest.raises(c.CandidateCodecError):
            c.decode_request_frame_v1(frame + extra)


@pytest.mark.parametrize('case', ['magic', 'version', 'unknown-kind', 'wrong-direction', 'zero-id', 'length',
                                  'put-zero', 'put-long', 'put-short-length', 'put-no-length', 'load-extra',
                                  'zero-tenant', 'zero-job', 'zero-invocation', 'version-zero', 'version-overflow', 'intent-ascii'])
def test_bad_request_header_parent_and_segments(case: str) -> None:
    """参数为独立坏帧；返回空；任何一项必须被实际解码入口拒绝。"""
    payload = parent_wire() + len(F_BYTES).to_bytes(4, 'big') + F_BYTES
    frame = raw_frame(1, payload)
    if case == 'magic': frame = b'X' + frame[1:]
    elif case == 'version': frame = frame[:8] + b'\x02' + frame[9:]
    elif case == 'unknown-kind': frame = frame[:9] + b'\x03' + frame[10:]
    elif case == 'wrong-direction': frame = raw_frame(0x81, payload)
    elif case == 'zero-id': frame = raw_frame(1, payload, UUID(int=0))
    elif case == 'length': frame = frame[:26] + (len(payload) + 1).to_bytes(4, 'big') + payload
    elif case == 'put-zero': frame = raw_frame(1, parent_wire() + bytes(4))
    elif case == 'put-long': frame = raw_frame(1, parent_wire() + (271797).to_bytes(4, 'big') + b'x' * 271797)
    elif case == 'put-short-length': frame = raw_frame(1, parent_wire() + (1).to_bytes(4, 'big') + F_BYTES)
    elif case == 'put-no-length': frame = raw_frame(1, parent_wire())
    elif case == 'load-extra': frame = raw_frame(2, parent_wire() + b'x')
    elif case.startswith('zero-'):
        offset = {'zero-tenant': 0, 'zero-job': 16, 'zero-invocation': 32}[case]
        bad = parent_wire()[:offset] + bytes(16) + parent_wire()[offset + 16:]
        frame = raw_frame(2, bad)
    elif case == 'version-zero': frame = raw_frame(2, parent_wire()[:48] + bytes(8) + PARENT.intent_sha256)
    elif case == 'version-overflow': frame = raw_frame(2, parent_wire()[:48] + (1 << 63).to_bytes(8, 'big') + PARENT.intent_sha256)
    else: frame = raw_frame(2, parent_wire()[:56] + PARENT.intent_sha256.hex().encode())
    with pytest.raises(c.CandidateCodecError): c.decode_request_frame_v1(frame)


@pytest.mark.parametrize('size', [0, 271797])
def test_encode_request_rejects_unbounded_f(size: int) -> None:
    """参数为非法F长度；返回空；编码入口须拒绝而非截断。"""
    with pytest.raises(c.CandidateCodecError):
        c.encode_request_frame_v1(c.PutCandidateRequestV1(REQUEST_ID, PARENT, b'x' * size))


@pytest.mark.parametrize('version', [True, 0, 1 << 63])
def test_exact_parent_integer_rejects_bool_and_limits(version: int) -> None:
    """参数为坏版本；返回空；精确整数边界必须拒绝。"""
    with pytest.raises(c.CandidateCodecError): replace(PARENT, invocation_version=version)


@pytest.mark.parametrize(('hosts', 'histories'), [(1, 1), (2, 3), (247, 1)])
def test_origin_single_multi_max_declared_coverage(hosts: int, histories: int) -> None:
    """参数为声明数；返回空；只证明形状/全声明覆盖，不认证G2真实required集合。"""
    raw = canonical(origin_document(hosts, histories))
    origin = c.decode_origin_manifest_v1(raw)
    assert origin.canonical_bytes == raw and origin.parent == PARENT
    assert len(origin.items) == 8 + hosts + histories
    assert [v.index for v in origin.registration.host_install_items] == list(range(hosts))
    assert [v.index for v in origin.registration.history_items] == list(range(histories))
    assert origin.scope_observation.fence_device == 17
    assert origin.definition[0].operation_id is c.DefinitionOperation.INITIALIZE
    assert origin.no_io.source is c.HistorySource.SEALED and origin.send.source is c.HistorySource.LIVE


@pytest.mark.parametrize('case', ['unknown-top', 'schema', 'schema-bool', 'top-list', 'parent-key', 'uuid-zero',
    'uuid-upper', 'uuid-short', 'uuid-invalid', 'hex-upper', 'hex-long', 'hex-not-string', 'generation-bool',
    'generation-zero', 'previous-missing', 'previous-same', 'ref-bare', 'ref-extra', 'ref-role', 'ref-index',
    'ref-bool', 'ref-negative', 'ref-overflow', 'ref-float', 'host-empty', 'history-empty', 'plural-not-list',
    'plural-repeat', 'plural-order', 'plural-omit', 'plural-dangling', 'item-extra', 'item-missing', 'item-duplicate',
    'item-order', 'item-shape', 'item-unknown-role', 'item-bytes-over', 'total-over', 'item-count', 'old-singular',
    'wrapper-index', 'wrapper-role', 'definition-count', 'definition-order', 'definition-op', 'definition-repeat',
    'scope-bitmap', 'scope-inode', 'locator-source', 'locator-local', 'head-bool', 'f-count', 'f-sha', 'bootstrap-digest'])
def test_origin_rejects_exact_schema_ref_coverage_and_bounds(case: str) -> None:
    """参数为单项合成反例；返回空；实际origin入口必须拒绝。"""
    doc = origin_document()
    registration = mapping(doc['registration'])
    items = array(doc['items'])
    definitions = array(doc['definition'])
    if case == 'unknown-top': doc['unknown'] = 1
    elif case == 'schema': doc['schema_name'] = 'other'
    elif case == 'schema-bool': doc['schema_version'] = True
    elif case == 'top-list':
        with pytest.raises(c.CandidateCodecError): c.decode_origin_manifest_v1(b'[]')
        return
    elif case == 'parent-key': mapping(doc['parent'])['retained'] = H
    elif case == 'uuid-zero': registration['ledger_id'] = str(UUID(int=0))
    elif case == 'uuid-upper': registration['ledger_id'] = 'ABCDEF01-0000-0000-0000-000000000001'
    elif case == 'uuid-short': registration['ledger_id'] = '1'
    elif case == 'uuid-invalid': registration['ledger_id'] = 'invalid'
    elif case == 'hex-upper': registration['bootstrap_sha256'] = 'AB' * 32
    elif case == 'hex-long': registration['bootstrap_sha256'] = H + '00'
    elif case == 'hex-not-string': registration['bootstrap_sha256'] = 1
    elif case == 'generation-bool': registration['generation'] = True
    elif case == 'generation-zero': registration['generation'] = 0
    elif case == 'previous-missing': registration['generation'] = 2
    elif case == 'previous-same':
        registration['generation'] = 2; registration['previous_id'] = registration['admission_id']
    elif case == 'ref-bare': registration['install_item'] = 0
    elif case == 'ref-extra': mapping(registration['install_item'])['path'] = '/no'
    elif case == 'ref-role': mapping(registration['install_item'])['role'] = 'JOB_GRANT'
    elif case == 'ref-index': mapping(registration['install_item'])['index'] = 1
    elif case == 'ref-bool': mapping(registration['install_item'])['index'] = False
    elif case == 'ref-negative': mapping(registration['install_item'])['index'] = -1
    elif case == 'ref-overflow': mapping(registration['install_item'])['index'] = 256
    elif case == 'ref-float':
        raw = canonical(doc).replace(b'"install_item":{"index":0', b'"install_item":{"index":0.0')
        with pytest.raises(c.CandidateCodecError): c.decode_origin_manifest_v1(raw)
        return
    elif case == 'host-empty': registration['host_install_items'] = []
    elif case == 'history-empty': registration['history_items'] = []
    elif case == 'plural-not-list': registration['host_install_items'] = ref('HOST_INSTALL')
    elif case == 'plural-repeat': array(registration['history_items'])[1] = ref('HISTORY_CLOSURE')
    elif case == 'plural-order': registration['host_install_items'] = list(reversed(array(registration['host_install_items'])))
    elif case == 'plural-omit': array(registration['host_install_items']).pop()
    elif case == 'plural-dangling': array(registration['host_install_items']).append(ref('HOST_INSTALL', 2))
    elif case == 'item-extra':
        items.append({'role': 'HOST_INSTALL', 'index': 2, 'byte_count': 1, 'raw_sha256': H})
        items.sort(key=lambda r: (str(mapping(r)['role']), int(str(mapping(r)['index']))))
    elif case == 'item-missing': items.pop()
    elif case == 'item-duplicate': items.append(deepcopy(items[-1]))
    elif case == 'item-order': items.reverse()
    elif case == 'item-shape': mapping(items[0])['extra'] = 1
    elif case == 'item-unknown-role': mapping(items[0])['role'] = 'UNKNOWN'
    elif case == 'item-bytes-over': mapping(items[0])['byte_count'] = 16777217
    elif case == 'total-over':
        for value in items[:5]: mapping(value)['byte_count'] = 16777216
    elif case == 'item-count':
        doc = origin_document(248, 1)
    elif case == 'old-singular': registration['host_install_item'] = registration.pop('host_install_items')
    elif case == 'wrapper-index': mapping(mapping(definitions[0])['wrapper_item'])['index'] = 2
    elif case == 'wrapper-role': mapping(mapping(definitions[0])['wrapper_item'])['role'] = 'HOST_INSTALL'
    elif case == 'definition-count': definitions.pop()
    elif case == 'definition-order': mapping(definitions[1])['ordinal'] = 1
    elif case == 'definition-op': mapping(definitions[0])['operation_id'] = 'NEW'
    elif case == 'definition-repeat': mapping(definitions[1])['operation_id'] = mapping(definitions[0])['operation_id']
    elif case == 'scope-bitmap': mapping(doc['scope_observation'])['transform_bitmap'] = 1
    elif case == 'scope-inode': mapping(doc['scope_observation'])['fence_inode'] = 0
    elif case == 'locator-source': mapping(mapping(doc['a0_locators'])['send'])['source'] = 'CURRENT'
    elif case == 'locator-local': mapping(mapping(doc['a0_locators'])['send'])['segment_receipt_ordinal'] = 65537
    elif case == 'head-bool': mapping(doc['capture_heads'])['observed_writer_epoch'] = True
    elif case == 'f-count': mapping(doc['f_identity'])['byte_count'] = 271797
    elif case == 'bootstrap-digest': registration['bootstrap_sha256'] = '02' * 32
    else: mapping(doc['f_identity'])['transport_sha256'] = 'broken'
    with pytest.raises(c.CandidateCodecError): c.decode_origin_manifest_v1(canonical(doc))


@pytest.mark.parametrize('bad', [b'', b'\xff', b'{}\n', b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1.5}', b'[' * 1100, b'x' * 65537])
def test_origin_json_encoding_duplicates_and_resource_rejected(bad: bytes) -> None:
    """参数为畸形JSON/编码/超限；返回空；不得默默正常化。"""
    with pytest.raises(c.CandidateCodecError): c.decode_origin_manifest_v1(bad)


def test_origin_canonical_and_exact_total_budget_positive() -> None:
    """无参数；返回空；规范bytes、前代和64MiB边界必须准确，仍非来源资格。"""
    doc = origin_document()
    registration = mapping(doc['registration'])
    registration['generation'] = 2; registration['previous_id'] = str(UUID(int=10))
    for i, value in enumerate(array(doc['items'])): mapping(value)['byte_count'] = 16777216 if i < 4 else 0
    raw = canonical(doc)
    parsed = c.decode_origin_manifest_v1(raw)
    assert sum(i.byte_count for i in parsed.items) == 67108864
    assert parsed.registration.previous_id == UUID(int=10)
    for changed in (raw + b' ', b'\xef\xbb\xbf' + raw, raw.replace(b',', b', ', 1)):
        with pytest.raises(c.CandidateCodecError): c.decode_origin_manifest_v1(changed)


@pytest.mark.parametrize('disposition', list(c.PublicationDisposition))
def test_put_response_data_roundtrip(disposition: c.PublicationDisposition) -> None:
    """参数为两个put候选状态；返回空；编码解码保持候选字段，不执行barrier。"""
    value = c.PutCandidateResponseV1(REQUEST_ID, PARENT, disposition, F_BYTES, sha256(F_BYTES).digest(), bytes(32))
    raw = c.encode_response_frame_v1(value)
    assert raw[:10] == b'DO20FIPC\x01\x81'
    assert c.decode_response_frame_v1(raw, REQUEST_ID) == value
    stored = c.OpaqueStoredCandidateV1(PARENT, F_BYTES, sha256(F_BYTES).digest(), bytes(32), disposition)
    assert stored.disposition is disposition


def test_load_response_only_observes_unknown_and_preserves_f() -> None:
    """无参数；返回空；完整合成包往返只读仍UNKNOWN，G1/G2未认证。"""
    value = load_response(); raw = c.encode_response_frame_v1(value)
    observed = c.decode_response_frame_v1(raw, REQUEST_ID)
    assert type(observed) is c.LoadCandidateResponseV1
    assert observed == value and observed.f_bytes == F_BYTES
    assert observed.historical_completion == 'UNKNOWN' and observed.bytes_observation == 'COMPLETE_BYTES_OBSERVED'
    assert raw[:10] == b'DO20FIPC\x01\x82'


@pytest.mark.parametrize('reason', list(c.ErrorReason))
@pytest.mark.parametrize('phase', list(c.ErrorPhase))
@pytest.mark.parametrize('named', list(c.NamedFinalObservation))
def test_all_closed_error_codes_roundtrip(reason: c.ErrorReason, phase: c.ErrorPhase, named: c.NamedFinalObservation) -> None:
    """参数为所有封闭组合；返回空；错误帧固定8B并保UNKNOWN/INCOMPLETE，不转成功。"""
    value = c.ErrorResponseV1(REQUEST_ID, reason, phase, named, None)
    raw = c.encode_response_frame_v1(value)
    assert len(raw) == 38 and c.decode_response_frame_v1(raw, REQUEST_ID) == value


@pytest.mark.parametrize('number', [-(1 << 31), -1, 5, (1 << 31) - 1])
def test_signed_errno_roundtrip(number: int) -> None:
    """参数为signed32 errno数据边界；返回空；字节无损，不猜测来源错误。"""
    value = c.ErrorResponseV1(REQUEST_ID, c.ErrorReason.PUBLICATION_UNKNOWN, c.ErrorPhase.REPLY, c.NamedFinalObservation.UNKNOWN, number)
    assert c.decode_response_frame_v1(c.encode_response_frame_v1(value), REQUEST_ID) == value


@pytest.mark.parametrize('number', [0, True, -(1 << 31) - 1, 1 << 31])
def test_errno_rejects_zero_bool_and_overflow(number: int) -> None:
    """参数为非法errno字段；返回空；零必须用None，不允许歧义。"""
    value = c.ErrorResponseV1(REQUEST_ID, c.ErrorReason.INPUT_INVALID, c.ErrorPhase.FRAME, c.NamedFinalObservation.UNKNOWN, number)
    with pytest.raises(c.CandidateCodecError): c.encode_response_frame_v1(value)


@pytest.mark.parametrize('case', ['error-reason', 'error-phase', 'error-named', 'error-length', 'request-id', 'put-disposition',
    'put-sha', 'put-extra', 'put-f-size', 'put-no-segment', 'load-f-sha', 'load-origin-sha', 'load-origin-size',
    'load-f-size', 'load-parent', 'load-extra', 'load-no-origin-length', 'load-truncated-f'])
def test_response_rejects_corruption_through_decode(case: str) -> None:
    """参数为畸形响应；返回空；实际分帧解码及关联/摘要入口必须拒绝。"""
    if case.startswith('error'):
        payload = b'\x00\x01\x01\x00' + bytes(4)
        if case == 'error-reason': payload = b'\xff\xff' + payload[2:]
        elif case == 'error-phase': payload = payload[:2] + b'\xff' + payload[3:]
        elif case == 'error-named': payload = payload[:3] + b'\xff' + payload[4:]
        else: payload += b'x'
        raw = raw_frame(0xFF, payload)
    elif case.startswith('put'):
        value = c.PutCandidateResponseV1(REQUEST_ID, PARENT, c.PublicationDisposition.CREATED_CANDIDATE_DURABLE,
                                         F_BYTES, sha256(F_BYTES).digest(), bytes(32))
        payload = c.encode_response_frame_v1(value)[30:]
        if case == 'put-disposition': payload = b'\xff' + payload[1:]
        elif case == 'put-sha': payload = payload[:-64] + bytes(32) + payload[-32:]
        elif case == 'put-extra': payload += b'x'
        elif case == 'put-f-size': payload = payload[:89] + bytes(4) + payload[93:]
        else: payload = b'\x01'
        raw = raw_frame(0x81, payload)
    else:
        value = load_response(); payload = c.encode_response_frame_v1(value)[30:]; end = 92 + len(F_BYTES)
        if case == 'request-id':
            with pytest.raises(c.CandidateCodecError): c.decode_response_frame_v1(raw_frame(0x82, payload), UUID(int=99))
            return
        if case == 'load-f-sha': payload = payload[:-64] + bytes(32) + payload[-32:]
        elif case == 'load-origin-sha': payload = payload[:-32] + bytes(32)
        elif case == 'load-origin-size': payload = payload[:end] + (65537).to_bytes(4, 'big') + payload[end + 4:]
        elif case == 'load-f-size': payload = payload[:88] + (271796).to_bytes(4, 'big') + payload[92:]
        elif case == 'load-parent': payload = UUID(int=77).bytes + payload[16:]
        elif case == 'load-extra': payload += b'x'
        elif case == 'load-no-origin-length': payload = payload[:end] + bytes(64)
        else: payload = payload[:92] + bytes(64)
        raw = raw_frame(0x82, payload)
    with pytest.raises(c.CandidateCodecError): c.decode_response_frame_v1(raw, REQUEST_ID)


def read_facts(raw: bytes) -> c.StableReadFactsV1:
    """参数为合成原文；返回相等四stat候选；无真实文件操作。"""
    ns = (1 << 63) + 123
    s = c.Stat9V1(1, 2, 501, 20, 0o100600, 1, len(raw), ns, ns + 1)
    return c.StableReadFactsV1(s, s, s, s, len(raw), sha256(raw).digest())


def complete_observed_candidate() -> c.OpaqueObservedCandidateV1:
    """无参数；返回完整12声明项及逐项相干事实；错误夹具断言失败，不执行IO。"""
    document = origin_document()
    for item in array(document['items']):
        mapping(item)['raw_sha256'] = sha256(b'x').hexdigest()
    mapping(document['registration'])['bootstrap_sha256'] = sha256(b'x').hexdigest()
    origin = canonical(document)
    parsed = c.decode_origin_manifest_v1(origin)
    f = read_facts(F_BYTES); o = read_facts(origin); item = read_facts(b'x')
    facts = (c.CandidateFileReadFactsV1('ORIGIN', None, o, o),
             *(c.CandidateFileReadFactsV1('ITEM', declared.ref, item, item) for declared in parsed.items),
             c.CandidateFileReadFactsV1('PROOF', None, f, f))
    assert len(parsed.items) == 12 and len(facts) == 14
    return c.OpaqueObservedCandidateV1(PARENT, F_BYTES, sha256(F_BYTES).digest(),
                                      sha256(origin).digest(), origin, facts)


def test_readonly_facts_preserve_large_ns_and_never_durable() -> None:
    """无参数；返回空；完整12项观察无损且过去恒UNKNOWN，错读事实拒绝。"""
    observed = complete_observed_candidate(); facts = observed.read_facts
    f = facts[-1].open1; o = facts[0].open1; item = facts[1].open1
    assert observed.bytes_observation == 'COMPLETE_BYTES_OBSERVED' and observed.historical_completion == 'UNKNOWN'
    assert observed.read_facts[0].open1.named_before.mtime_ns == (1 << 63) + 123
    assert int(json.loads(str((1 << 63) + 123))) == (1 << 63) + 123
    with pytest.raises(c.CandidateCodecError): replace(f.named_before, mtime_ns=True)
    with pytest.raises(c.CandidateCodecError): replace(f, byte_count=len(F_BYTES) + 1)
    with pytest.raises(c.CandidateCodecError): replace(f, fd_after=replace(f.named_before, ino=99))
    with pytest.raises(c.CandidateCodecError): c.CandidateFileReadFactsV1('ITEM', None, item, item)
    with pytest.raises(c.CandidateCodecError): c.CandidateFileReadFactsV1('PROOF', None, f, o)
    for bad in ((), facts[::-1], (facts[0], facts[1], facts[1], facts[-1])):
        with pytest.raises(c.CandidateCodecError): replace(observed, read_facts=bad)
    with pytest.raises(c.CandidateCodecError): replace(observed, f_transport_sha256=bytes(32))
    with pytest.raises(c.CandidateCodecError): replace(observed, origin_sha256=bytes(32))


@pytest.mark.parametrize('case', ['missing-one', 'missing-eleven', 'no-items', 'extra', 'duplicate', 'reordered',
    'wrong-role', 'wrong-index', 'item-hash', 'item-length', 'parent', 'F-hash', 'F-length',
    'origin-hash', 'origin-length', 'origin-bytes', 'origin-noncanonical', 'origin-parent',
    'origin-F-hash', 'origin-F-length', 'proof-hash', 'proof-length', 'endpoint'])
def test_complete_observation_rejects_incoherent_declared_package(case: str) -> None:
    """参数为同包关联反例；返回空；真实构造必须拒绝，不删12声明项求绿。"""
    good = complete_observed_candidate(); facts = good.read_facts
    changes: dict[str, c.JsonValue] = {}  # 只用于origin JSON变体，不充当DTO参数包。
    with pytest.raises(c.CandidateCodecError):
        if case == 'missing-one': replace(good, read_facts=facts[:2] + facts[3:])
        elif case == 'missing-eleven': replace(good, read_facts=(facts[0], facts[1], facts[-1]))
        elif case == 'no-items': replace(good, read_facts=(facts[0], facts[-1]))
        elif case == 'extra': replace(good, read_facts=facts[:-1] + (facts[1], facts[-1]))
        elif case == 'duplicate': replace(good, read_facts=facts[:2] + (facts[1],) + facts[3:])
        elif case == 'reordered': replace(good, read_facts=(facts[0], facts[2], facts[1]) + facts[3:])
        elif case in ('wrong-role', 'wrong-index'):
            ref_value = (c.ItemRefV1(c.decode_origin_manifest_v1(good.origin_manifest_bytes).items[0].ref.role, 99)
                         if case == 'wrong-index' else c.ItemRefV1(c.OriginRole.HISTORY_CLOSURE, 0))
            replace(good, read_facts=(facts[0], replace(facts[1], item_ref=ref_value)) + facts[2:])
        elif case in ('item-hash', 'item-length'):
            read = replace(read_facts(b'xx'), raw_sha256=facts[1].open1.raw_sha256) if case == 'item-length' else replace(facts[1].open1, raw_sha256=bytes(32))
            replace(good, read_facts=(facts[0], replace(facts[1], open1=read, open2=read)) + facts[2:])
        elif case == 'parent': replace(good, parent=replace(PARENT, tenant_id=UUID(int=99)))
        elif case in ('F-hash', 'F-length'):
            f = b'z' * (len(F_BYTES) + (case == 'F-length'))
            replace(good, f_bytes=f, f_transport_sha256=sha256(f).digest())
        elif case in ('origin-hash', 'origin-length', 'proof-hash', 'proof-length'):
            index = 0 if case.startswith('origin') else len(facts) - 1
            read = replace(read_facts(b'xx'), raw_sha256=facts[index].open1.raw_sha256) if case.endswith('length') else replace(facts[index].open1, raw_sha256=bytes(32))
            changed = replace(facts[index], open1=read, open2=read)
            replace(good, read_facts=facts[:index] + (changed,) + facts[index + 1:])
        elif case == 'origin-bytes': replace(good, origin_manifest_bytes=b'{}')
        elif case == 'origin-noncanonical': replace(good, origin_manifest_bytes=good.origin_manifest_bytes + b'\n')
        elif case.startswith('origin-'):
            document: c.JsonMap = json.loads(good.origin_manifest_bytes)
            if case == 'origin-parent': changes['tenant_id'] = str(UUID(int=99)); mapping(document['parent']).update(changes)
            elif case == 'origin-F-hash': mapping(document['f_identity'])['transport_sha256'] = '00' * 32
            else: mapping(document['f_identity'])['byte_count'] = len(F_BYTES) + 1
            raw = canonical(document); read = read_facts(raw)
            replace(good, origin_manifest_bytes=raw, origin_sha256=sha256(raw).digest(),
                    read_facts=(replace(facts[0], open1=read, open2=read),) + facts[1:])
        else: replace(good, read_facts=(facts[-1],) + facts[1:])


def test_b1_twelve_columns_are_only_snapshot_values() -> None:
    """无参数；返回空；已结束admission可作typed观察，不生成来源或消费资格。"""
    snapshot = c.B1RegistrationSnapshotV1(UUID(int=4), UUID(int=5), UUID(int=6), 1, True,
        PARENT.tenant_id, PARENT.job_run_id, PARENT.invocation_id, PARENT.invocation_version,
        PARENT.intent_sha256, 'ISSUED', 1)
    assert snapshot.admission_ended and snapshot.observed_q29_state == 'ISSUED'
    with pytest.raises(c.CandidateCodecError): replace(snapshot, generation=True)
    with pytest.raises(c.CandidateCodecError): replace(snapshot, intent_sha=bytes(64))
