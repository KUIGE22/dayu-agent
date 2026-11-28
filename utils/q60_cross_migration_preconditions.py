"""执行原 ACL 前检查登记的跨迁移/图缺边对象；只读实际身份，不替代权限、来源和闭集校验。"""

from hashlib import sha256

from sqlalchemy import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock
from utils import check_q60_cross_migration as manifest
from utils import check_q60_install_order as order
from utils import q60_post_create as guard

_PROBES = {
    "to_regprocedure": "SELECT pg_catalog.to_regprocedure(%s)::oid",
    "to_regclass": "SELECT pg_catalog.to_regclass(%s)::oid",
    "to_regnamespace": "SELECT pg_catalog.to_regnamespace(%s)::oid",
}
_MANIFEST_SHA = "64667d1ece84e37bbeeb865f25e868ad748bc192eafe566f7cd31b06f58b80a4"


def assert_acl_cross_preconditions(connection: Connection, witness: MigrationLockWitness,
                                   source: bytes) -> list[dict[str, JsonValue]]:
    """参数为原根连接、原锁和待执行 ACL 原字节；返回实际存在性证据；缺对象抛 55000，未封闭集合抛 0A000。

    非登记语句仍必须经过调用方原 ACL 守卫。登记对象即使存在也不清除 unresolved，
    更不允许继承旧权限；后续保护面、属主、ACL 精确转移校验保持不变。
    """
    assert_migration_lock(connection, witness)
    raw = (manifest.ROOT / manifest.MANIFEST).read_bytes()
    if sha256(raw).hexdigest() != _MANIFEST_SHA:
        raise ValueError("Q60_CROSS_MIGRATION_MANIFEST_PIN_DRIFT")
    document = manifest.validate_manifest(raw, manifest.ROOT)
    digest = sha256(source).hexdigest()
    results: list[dict[str, JsonValue]] = []
    for entry in order.rows(document, "entries"):
        if entry["sql_sha256"] != digest:
            continue
        for target in order.rows(entry, "targets"):
            probe = order.text_value(target["probe"])
            if probe not in _PROBES:
                guard._deny(connection, "0A000", "Q60_CROSS_MIGRATION_CLOSED_SET_REQUIRED:" + order.text_value(entry["id"]))
            signature = order.text_value(target["signature"])
            oid = connection.exec_driver_sql(_PROBES[probe], (signature,)).scalar_one()
            if oid is None:
                guard._deny(connection, "55000", "Q60_CROSS_MIGRATION_PRECONDITION_MISSING:" +
                            order.text_value(entry["id"]) + ":" + order.text_value(target["identity"]))
            if type(oid) is not int or oid <= 0:
                raise ValueError("Q60_CROSS_MIGRATION_OID_INVALID")
            results.append({"identity": target["identity"], "oid": oid, "probe": probe,
                            "validation_status": "ran", "presence": True,
                            "authority_verified": False, "unresolved_retained": True})
    return results
