"""在原 0008 的隔离 PG16.14 读回真实 ARC 物理槽及退休回执。"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine

from dayu.investment.domain.evidence import canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_arc_slots import (
    read_f0_arc_reup,
    read_f0_arc_slots,
    read_f0_retired_arc,
)
from dayu.investment.storage.migrations._f0_baseline_relations import read_f0_baseline_relations
from dayu.investment.storage.migrations._f0_correlation_schema import (
    _ADD_AUTHORITY_COLUMNS,
    _ARC_CONSTRAINTS,
    _PARENT_KEYS,
    _REQUIRE_BACKFILLED_FIELDS,
    install_f0_correlation_schema,
)
from dayu.investment.storage.migrations._migration_authority_carrier import (
    CarrierIdentity,
    provision_migration_authority_carrier,
)
from dayu.investment.storage.migrations._migration_authority_history import _role_bytes
from dayu.investment.storage.migrations._migration_authority_roles import read_migration_authority_roles
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_authority_history import (
    _BASELINE,
    _EXECUTOR,
    _FEATURE,
    _OWNER,
    _append,
)
from tests.integration.investment.test_b0_f0_authority_roles import _create_roles
from tests.integration.investment.test_b0_f0_predecessor_lineage import committed_case_pg as committed_case_pg

pytestmark = pytest.mark.integration

_ARC = "dayu_platform.agent_run_correlations"
_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"


def _install(
    engine: Engine, anchor: CarrierIdentity, prior: UUID, *, first: bool, wrong_column: bool = False,
) -> tuple[UUID, bytes]:
    """在原父表安装冻结物理定义和合成回执。返回已提交安装 ID 及 ARC 像。"""
    with engine.begin() as conn:
        lock = acquire_migration_lock(conn)
        baseline = canonical_json_bytes(read_f0_arc_slots(conn, lock).receipt_fields())
        operation = uuid4()
        receipt = _append(
            conn, lock, anchor, operation, prior, "BASELINE_CAPTURE", "BASELINE_0008",
            anchor.database_oid, _BASELINE, baseline, baseline,
        )
        _create_roles(conn)
        owner, executor = read_migration_authority_roles(conn)
        for catalog, kind in ((owner, "FUNCTION_OWNER"), (executor, "SYSTEM_EXECUTOR")):
            receipt = _append(
                conn, lock, anchor, operation, receipt, "OBJECT_CREATE", kind,
                catalog["role_oid"], catalog["role_name"], None, _role_bytes(catalog),
            )
        if first:
            install_f0_correlation_schema(conn)
        else:
            # 空数据夹具按冻结原物理语句再次安装；完整迁移接线仍是独立工作。
            for sql in (_PARENT_KEYS, _ADD_AUTHORITY_COLUMNS, _REQUIRE_BACKFILLED_FIELDS, _ARC_CONSTRAINTS):
                for statement in sql.strip().splitlines():
                    conn.exec_driver_sql(statement)
        conn.exec_driver_sql(
            f"GRANT SELECT (id, original_invocation_attempt_id) ON {_ARC} TO {_OWNER}"
        )
        if wrong_column:
            conn.exec_driver_sql(f"ALTER TABLE {_ARC} ALTER COLUMN invocation_authority_slot_active DROP DEFAULT")
        installed = canonical_json_bytes(read_f0_arc_slots(conn, lock).receipt_fields())
        return _append(
            conn, lock, anchor, operation, receipt, "REVISION_INSTALL", "REVISION_0010",
            anchor.database_oid, _FEATURE, baseline, installed,
        ), installed


def _drop_added_slots(connection: Connection) -> None:
    """标准 DDL 移除夹具新增的列、索引和父键。目录故障由调用方处理。"""
    connection.exec_driver_sql("DROP INDEX dayu_platform.uq_arc_one_active_invocation_authority_per_job")
    for statement in reversed(_ARC_CONSTRAINTS.strip().splitlines()):
        if statement.startswith("ALTER TABLE"):
            name = statement.split(" ADD CONSTRAINT ", 1)[1].split()[0]
            connection.exec_driver_sql(f"ALTER TABLE {_ARC} DROP CONSTRAINT {name} RESTRICT")
    for statement in reversed(_ADD_AUTHORITY_COLUMNS.strip().splitlines()):
        name = statement.split(" ADD COLUMN ", 1)[1].split()[0]
        connection.exec_driver_sql(f"ALTER TABLE {_ARC} DROP COLUMN {name} RESTRICT")
    connection.exec_driver_sql(
        "ALTER TABLE dayu_platform.job_attempts DROP CONSTRAINT uq_job_attempt_exact_authority RESTRICT"
    )
    connection.exec_driver_sql(
        "ALTER TABLE dayu_platform.job_leases DROP CONSTRAINT uq_job_lease_exact_authority RESTRICT"
    )


def _retire(
    engine: Engine, anchor: CarrierIdentity, install: UUID, before: bytes,
    *, wrong_target: bool = False, extra_slot: bool = False,
) -> UUID:
    """用实际 DROP COLUMN 后像写入合成退休回执；返回已提交 ID。"""
    with engine.begin() as conn:
        lock = acquire_migration_lock(conn)
        conn.exec_driver_sql(f"REVOKE SELECT (id, original_invocation_attempt_id) ON {_ARC} FROM {_OWNER}")
        _drop_added_slots(conn)
        conn.exec_driver_sql(f"DROP ROLE {_OWNER}, {_EXECUTOR}")
        if extra_slot:
            conn.exec_driver_sql(f"ALTER TABLE {_ARC} ADD COLUMN unrelated integer")
            conn.exec_driver_sql(f"ALTER TABLE {_ARC} DROP COLUMN unrelated RESTRICT")
        after = read_f0_arc_slots(conn, lock).receipt_fields()
        after["resolved_target"] = "0007_strict_evidence" if wrong_target else _BASELINE
        return _append(
            conn, lock, anchor, uuid4(), install, "REVISION_RETIRE", "REVISION_0010",
            anchor.database_oid, _FEATURE, before, canonical_json_bytes(after),
        )


def test_trusted_retired_arc_preserves_original_and_resolves_sparse_reup(committed_case_pg: Engine) -> None:
    """验证合成退休回执、原严格入口拒绝、重装物理键及第二轮墓碑。"""
    with committed_case_pg.begin() as conn:
        lock = acquire_migration_lock(conn)
        baseline = read_f0_baseline_relations(conn, lock)
        original = read_f0_arc_slots(conn, lock)
        anchor = provision_migration_authority_carrier(conn, lock)
        assert baseline.relations[0].relation_oid == original.relation_oid
        assert [col.number for col in original.live()] == list(range(1, 13))

    installed, before = _install(committed_case_pg, anchor, anchor.receipt_id, first=True)
    retired_id = _retire(committed_case_pg, anchor, installed, before)
    with committed_case_pg.connect() as conn, conn.begin() as transaction:
        lock = acquire_migration_lock(conn)
        retired = read_f0_retired_arc(conn, lock, anchor)
        assert retired.receipt_id == retired_id
        assert retired.catalog.live() == original.live()
        assert [col.number for col in retired.catalog.attributes if col.dropped] == list(range(13, 27))
        with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
            read_f0_baseline_relations(conn, lock)

        for sql in (_PARENT_KEYS, _ADD_AUTHORITY_COLUMNS, _REQUIRE_BACKFILLED_FIELDS, _ARC_CONSTRAINTS):
            for statement in sql.strip().splitlines():
                conn.exec_driver_sql(statement)
        reup = read_f0_arc_reup(conn, lock, retired)
        assert [col.number for col in reup.catalog.live()] == [*range(1, 13), *range(27, 41)]
        assert reup.catalog.attributes[:26] == retired.catalog.attributes
        keys = {key.name: key for key in reup.constraints}
        assert keys["uq_arc_full_authority"].numbers == (2, 3, 1, 6, 27, 28, 29)
        assert keys["fk_arc_original_exact_attempt"].numbers == (2, 3, 27, 28, 29)
        assert keys["fk_arc_original_exact_attempt"].referenced_columns == (
            "tenant_id", "job_run_id", "id", "fence", "lease_token_sha256",
        )
        indexes = {index.name: index for index in reup.indexes}
        assert indexes["uq_arc_tenant_send_authority"].numbers == (2, 30)

        conn.exec_driver_sql(f"ALTER TABLE {_ARC} DROP CONSTRAINT uq_arc_tenant_send_authority RESTRICT")
        conn.exec_driver_sql(
            f"ALTER TABLE {_ARC} ADD CONSTRAINT uq_arc_tenant_send_authority UNIQUE (send_authority_id,tenant_id)"
        )
        with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
            read_f0_arc_reup(conn, lock, retired)
        transaction.rollback()

    next_install, next_before = _install(committed_case_pg, anchor, retired_id, first=False)
    next_retire = _retire(committed_case_pg, anchor, next_install, next_before)
    with committed_case_pg.begin() as conn:
        latest = read_f0_retired_arc(conn, acquire_migration_lock(conn), anchor)
        assert latest.receipt_id == next_retire
        assert latest.catalog.live() == original.live()
        assert [col.number for col in latest.catalog.attributes if col.dropped] == list(range(13, 41))


@pytest.mark.parametrize("drift", ("unreceipted", "other-target", "unrelated-slot", "wrong-install", "wrong-retire", "wrong-head"))
def test_trusted_retired_arc_rejects_unproved_slots(committed_case_pg: Engine, drift: str) -> None:
    """验证无退休来源、目标不符、额外物理槽分别拒绝。"""
    with committed_case_pg.begin() as conn:
        anchor = provision_migration_authority_carrier(conn, acquire_migration_lock(conn))
    installed, before = _install(
        committed_case_pg, anchor, anchor.receipt_id, first=True, wrong_column=drift == "wrong-install",
    )
    if drift != "unreceipted":
        _retire(
            committed_case_pg, anchor, installed, before,
            wrong_target=drift == "other-target", extra_slot=drift == "wrong-retire",
        )
    with committed_case_pg.begin() as conn:
        lock = acquire_migration_lock(conn)
        if drift == "unreceipted":
            conn.exec_driver_sql(
                f"REVOKE SELECT (id, original_invocation_attempt_id) ON {_ARC} FROM {_OWNER}"
            )
            _drop_added_slots(conn)
        if drift == "wrong-head":
            conn.exec_driver_sql("UPDATE public.alembic_version SET version_num = '0007_strict_evidence'")
        if drift == "unrelated-slot":
            conn.exec_driver_sql(f"ALTER TABLE {_ARC} ADD COLUMN unrelated integer")
            conn.exec_driver_sql(f"ALTER TABLE {_ARC} DROP COLUMN unrelated RESTRICT")
        with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
            read_f0_retired_arc(conn, lock, anchor)


@pytest.mark.parametrize("setting", ("transaction_read_only = on", "session_replication_role = replica"))
def test_arc_slot_capture_requires_migration_session(committed_case_pg: Engine, setting: str) -> None:
    """非原始写迁移会话不能捕获可入回执的物理证据。"""
    with committed_case_pg.begin() as conn:
        conn.exec_driver_sql(f"SET LOCAL {setting}")
        lock = acquire_migration_lock(conn)
        with pytest.raises(PlatformMigrationAdmissionError, match=_DRIFT):
            read_f0_arc_slots(conn, lock)
