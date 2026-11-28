"""M3 运行期 admission 的当前登录、真实目标与权限漂移负例，不连接数据库。"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy.sql.elements import TextClause

from dayu.investment.storage import human_session_runtime as runtime
from dayu.investment.storage.human_session_protocols import HumanSessionRepositoryError
from tests.investment.test_human_session import _verified


@pytest.mark.parametrize("fault", ["none", "app", "verifier", "identity", "tables", "owner", "count", "body", "roles", "grantable"])
def test_runtime_pair_requires_current_closed_authority(fault: str) -> None:
    """参数为当前权限或身份漂移；正例只读准入，负例必须拒绝且无写；失配抛断言。"""
    app, verifier, app_connection, verifier_connection = MagicMock(), MagicMock(), MagicMock(), MagicMock()
    app.connect.return_value.__enter__.return_value = app_connection
    verifier.connect.return_value.__enter__.return_value = verifier_connection
    identity = ("isolated", 16384, "127.0.0.1", 5432, datetime.now(UTC))
    rows: list[tuple[str, str, bool, str, list[str], list[str], bool]] = []
    for matched in runtime._BODY.finditer(runtime.M3_SCHEMA_DDL):
        name, body = matched[1], matched[2]
        roles = ["dayu_published_brief_ack_owner"]
        if name in {"record_decision", "read_decision"}:
            roles.append("dayu_platform_app")
        if name in {"register_session", "revoke_session"}:
            roles.append("dayu_human_session_verifier")
        configuration = ["search_path=pg_catalog"] + ([] if name == "reject_change" else ["row_security=on"])
        rows.append((name, body, name not in ("reject_change", "provision_subject"), "dayu_published_brief_ack_owner", configuration, sorted(roles), False))
    if fault == "count":
        rows.pop()
    elif fault in {"body", "roles", "grantable"}:
        first = rows[0]
        rows[0] = (first[0], "tampered" if fault == "body" else first[1], first[2], first[3], first[4],
                   ["PUBLIC"] if fault == "roles" else first[5], fault == "grantable")

    def answer(statement: TextClause) -> MagicMock:
        """参数为固定准入查询；返回对应当前目录替身；未知查询抛断言。"""
        result = MagicMock()
        if statement is runtime._APP:
            result.scalar_one_or_none.return_value = fault != "app"
        elif statement is runtime._VERIFIER:
            result.scalar_one_or_none.return_value = fault != "verifier"
        elif statement is runtime._OWNER:
            result.scalar_one_or_none.return_value = fault != "owner"
        elif statement is runtime._TABLES:
            result.scalar_one.return_value = fault != "tables"
        elif statement is runtime._METADATA_AUTHORITY:
            result.scalar_one_or_none.return_value = True
        elif statement is runtime._ROUTINES:
            result.all.return_value = rows
        elif statement is runtime._IDENTITY:
            result.one.return_value = identity
        else:
            raise AssertionError("Unexpected admission query")
        return result

    app_connection.execute.side_effect = verifier_connection.execute.side_effect = answer
    if fault == "identity":
        def other_identity(statement: TextClause) -> MagicMock:
            """参数为 verifier 查询；仅将实际目标改为另一个物理库；未知查询抛断言。"""
            result = answer(statement)
            if statement is runtime._IDENTITY:
                result.one.return_value = ("other", *identity[1:])
            return result
        verifier_connection.execute.side_effect = other_identity
    if fault == "none":
        runtime.probe_human_session_runtime(app, verifier)
        app_connection.exec_driver_sql.assert_any_call("SET TRANSACTION READ ONLY")
        app_connection.exec_driver_sql.assert_any_call("SET LOCAL ROLE dayu_platform_app")
        verifier_connection.exec_driver_sql.assert_called_once_with("SET TRANSACTION READ ONLY")
    else:
        with pytest.raises(runtime.HumanSessionRuntimeAdmissionError):
            runtime.probe_human_session_runtime(app, verifier)


@pytest.mark.parametrize("far_future", [False, True])
def test_verifier_waits_for_actual_backend_clock_without_rewriting_fact(far_future: bool) -> None:
    """参数为时差种类；只在后端真实越过验证时刻后原样登记，过大偏差拒绝；失配抛断言。"""
    verified = _verified()
    engine, clock_connection, writer = MagicMock(), MagicMock(), MagicMock()
    for connection in (clock_connection, writer):
        connection.__enter__.return_value = connection
    engine.connect.side_effect = [clock_connection, writer]
    writer.execute.return_value.scalar_one.return_value = verified.verified_at
    clock_connection.execute.return_value.scalar_one.side_effect = [
        verified.verified_at - timedelta(seconds=1) if far_future else verified.verified_at - timedelta(milliseconds=1),
        verified.verified_at + timedelta(milliseconds=1),
    ]
    store = runtime.PostgresClockConfirmedHumanSessionVerifierRepository(engine)
    if far_future:
        with pytest.raises(HumanSessionRepositoryError, match="^M3_VERIFIER_CLOCK_NOT_CONFIRMED$"):
            store.register(verified)
        assert engine.connect.call_count == 1
        writer.execute.assert_not_called()
    else:
        store.register(verified)
        assert clock_connection.execute.call_count == 2
        assert writer.execute.call_args.args[1]["verified"] == verified.verified_at
        writer.commit.assert_called_once()
