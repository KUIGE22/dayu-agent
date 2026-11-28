"""原 Alembic 0007 重建后，以真实 PG16 目录验收 0006 再升级桥。"""

from collections.abc import Callable
from json import loads
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_receipt import capture_f0_baseline_receipt
from dayu.investment.storage.migrations._f0_baseline_relations import _PREDECESSOR
from dayu.investment.storage.migrations._f0_installed_receipt import _record, _records
from dayu.investment.storage.migrations._f0_retained_0006 import _TARGET as _START, read_f0_retained_0006
from dayu.investment.storage.migrations._f0_retained_0007 import _TARGET, read_f0_retained_0007
from dayu.investment.storage.migrations._f0_reup_0006 import assert_f0_reup_0006_bridge
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.conftest import PlatformCluster
from tests.integration.investment.test_b0_f0_alembic_empty import empty_cluster as empty_cluster
from tests.integration.investment.test_b0_f0_retained_0007 import _config

pytestmark = pytest.mark.integration
_CONFLICT = "^MIGRATION_AUTHORITY_RECONCILIATION_CONFLICT$"
_CATALOG_DRIFT = "^MIGRATION_DAG_ORACLE_MISMATCH$"


def _table(receipt: dict[str, JsonValue], table: str) -> dict[str, JsonValue]:
    """查找目录中唯一的指定表。"""
    (row,) = (row for row in _records(receipt["relations"]) if row["name"] == table)
    return row


def _item(table: dict[str, JsonValue], group: str, name: str) -> dict[str, JsonValue]:
    """查找表内唯一的指定目录对象。"""
    (row,) = (row for row in _records(table[group]) if row["name"] == name)
    return row


def test_native_0007_recreation_preserves_0006_catalog_and_resolves_fresh_oids(empty_cluster: PlatformCluster) -> None:
    """在原 0007 真实再升级前后核对物理目录与保留数据。"""
    company = uuid4()
    engine = create_engine(empty_cluster.bootstrap_dsn, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as writer, engine.connect() as observer:
            config = _config(writer)
            command.upgrade(config, _PREDECESSOR)
            with observer.begin():
                assert observer.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                observer.execute(
                    text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:id,'Synthetic B5 re-up')"),
                    {"id": company},
                )
                prior_0008 = capture_f0_baseline_receipt(observer, acquire_migration_lock(observer)).catalog_bytes
            command.downgrade(config, _TARGET)
            with observer.begin():
                prior_0007 = read_f0_retained_0007(observer, acquire_migration_lock(observer), prior_0008)
            command.downgrade(config, _START)
            with observer.begin():
                start = read_f0_retained_0006(observer, acquire_migration_lock(observer), prior_0007)
            command.upgrade(config, _TARGET)
            with observer.begin():
                assert (
                    observer.exec_driver_sql("SELECT version_num FROM ONLY public.alembic_version").scalar_one()
                    == _TARGET
                )
                assert observer.exec_driver_sql("SELECT count(*) FROM dayu_platform.facts").scalar_one() == 0
            command.upgrade(config, _PREDECESSOR)
            with observer.begin():
                recreated_0008 = capture_f0_baseline_receipt(observer, acquire_migration_lock(observer)).catalog_bytes
            command.downgrade(config, _TARGET)
            with observer.begin():
                recreated_0007 = read_f0_retained_0007(observer, acquire_migration_lock(observer), recreated_0008)
                assert (
                    observer.execute(
                        text("SELECT legal_name FROM dayu_platform.companies WHERE id=:id"),
                        {"id": company},
                    ).scalar_one()
                    == "Synthetic B5 re-up"
                )
            with observer.begin() as transaction:
                lock = acquire_migration_lock(observer)
                observer.exec_driver_sql(
                    "GRANT EXECUTE ON FUNCTION dayu_platform.evidence_decimal_valid(numeric) TO PUBLIC"
                )
                with pytest.raises(PlatformMigrationAdmissionError, match=_CATALOG_DRIFT):
                    read_f0_retained_0007(observer, lock, recreated_0008)
                transaction.rollback()
            assert_f0_reup_0006_bridge(start, prior_0007, recreated_0007)

            previous, recreated = _record(loads(prior_0007)), _record(loads(recreated_0007))
            assert _record(loads(start))["arc_slots"] == previous["arc_slots"] == recreated["arc_slots"]
            assert _table(previous, "securities")["relation_oid"] == _table(recreated, "securities")["relation_oid"]
            assert _table(previous, "facts")["relation_oid"] != _table(recreated, "facts")["relation_oid"]
            assert (
                _item(_table(recreated, "facts"), "constraints", "fk_facts_prior")["referenced_relation_oid"]
                == (_table(recreated, "facts")["relation_oid"])
            )
            assert (
                _item(_table(recreated, "facts"), "constraints", "fk_facts_security_ticker")["index_oid"]
                == (_item(_table(recreated, "securities"), "indexes", "uq_securities_company_id_id_ticker")["oid"])
            )

            def stable_table(receipt: dict[str, JsonValue]) -> None:
                """在保留表注入本不允许变化的物理身份。"""
                _table(receipt, "organizations")["relation_oid"] = _table(receipt, "facts")["relation_oid"]

            def stale_reference(receipt: dict[str, JsonValue]) -> None:
                """用回退前的证券新键替换再升级后的 FK 目标索引。"""
                _item(_table(receipt, "facts"), "constraints", "fk_facts_security_ticker")["index_oid"] = _item(
                    _table(previous, "securities"), "indexes", "uq_securities_company_id_id_ticker"
                )["oid"]

            def wrong_routine(receipt: dict[str, JsonValue]) -> None:
                """让原证据触发器指向另一个实际函数。"""
                (routine,) = (
                    item for item in _records(receipt["routines"]) if item["name"] == "evidence_link_digest_insert"
                )
                _item(_table(receipt, "facts"), "triggers", "facts_append_only_trigger")["routine_oid"] = routine["oid"]

            def old_recreated_oid(receipt: dict[str, JsonValue]) -> None:
                """让应重建的物理表误用旧 OID。"""
                _table(receipt, "facts")["relation_oid"] = _table(previous, "facts")["relation_oid"]

            def changed_arc(receipt: dict[str, JsonValue]) -> None:
                """替换保留 ARC 物理槽目录的行类型身份。"""
                _record(receipt["arc_slots"])["rowtype_oid"] = _table(receipt, "facts")["rowtype_oid"]

            tamper_cases: tuple[Callable[[dict[str, JsonValue]], None], ...] = (
                stable_table,
                stale_reference,
                wrong_routine,
                old_recreated_oid,
                changed_arc,
            )
            for tamper in tamper_cases:
                invalid = _record(loads(recreated_0007))
                tamper(invalid)
                with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                    assert_f0_reup_0006_bridge(start, prior_0007, canonical_json_bytes(invalid))
            with pytest.raises(PlatformMigrationAdmissionError, match=_CONFLICT):
                assert_f0_reup_0006_bridge(start, recreated_0007, prior_0007)
    finally:
        engine.dispose()
