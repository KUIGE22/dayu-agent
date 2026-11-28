"""验证真实 R21 受限审核命令在独占 PostgreSQL 完成提交、零写重放和原读回。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from os import defpath, environ
from pathlib import Path
from secrets import token_hex
from subprocess import DEVNULL, CompletedProcess, run
from sys import executable
from typing import Literal
from uuid import UUID, uuid4

from psycopg import Error
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import o08_native_buy_policy_parents as parents
from tests.integration.investment import o11_buy_veto_fixture as o11
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_native_o08_protected_buy_execution as policy_fixture
from tests.integration.investment import test_b0_o26_eligible_preproposal_sources as original
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_o16_prerequisite_install as p1
from tests.integration.investment import test_b0_shadow_research_continuation_worker as research
from tests.integration.investment.o08_native_buy_execution_fixture import prepare_native_buy_market
from tests.integration.investment.o16_r21_mark_fixture import (
    R21MarkFixture,
    R21ReferenceFixture,
    stage_r21_market_mark,
    stage_r21_prior_close,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_research_continuation_worker import (
    empty_research_pg as empty_research_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration
_INSTALL_PREFIX = "SHADOW_R21_APPROVAL_INSTALLED"
_INSTALL_SOURCE_SHA256 = "700ea4e38bfeaf2dea6137967d685c2ef340522c95e51fafb6c207320fcfdf6e"
_REVIEW_ROLE = "dayu_r21_approval_executor"
_INSTALL_SCHEMA = "dayu_shadow_o16"
_MARKER_PREFIX = "DAYU_SHADOW_O16_COHORT_R21_V1"
_REVIEW_MODULE = "dayu.investment.storage.postgres_shadow_o16"
_REVIEW_DSN = "DAYU_SHADOW_R21_REVIEW_DSN"
_DENIED = "SHADOW_AUTHORIZATION_DENIED"
_INVALID_MARK = "O16_R21_VALUATION_SOURCE_INVALID"
_INVALID_REFERENCE = "O16_R21_REFERENCE_SOURCE_INVALID"
_PRECONDITION = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
_ACTIVE_ORG = text("""
    INSERT INTO dayu_platform.organizations(id,slug,display_name,status)
    VALUES (:tenant,:slug,'Synthetic R21 cohort','active')
""")
_SET_STATUS = text("UPDATE dayu_platform.organizations SET status=:status WHERE id=:tenant")
_APPROVE_MARK = text("""
    SELECT * FROM dayu_shadow_o16.approve_r21_mark_v1(
      :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),
      CAST(:content_sha256 AS char(64)),CAST(:market_bytes_sha256 AS char(64)),CAST(:source_roster_sha256 AS char(64)))
""")
_APPROVE_REFERENCE = text("""
    SELECT * FROM dayu_shadow_o16.approve_r21_prior_close_v1(
      :tenant_id,:unit_id,CAST(:unit_version AS bigint),CAST(:unit_sha256 AS char(64)),CAST(:decision_slot_id AS uuid),
      CAST(:content_sha256 AS char(64)),CAST(:market_bytes_sha256 AS char(64)),CAST(:source_roster_sha256 AS char(64)))
""")
_PRIVATE_WRITE = text("""
    SELECT dayu_shadow_o16._insert_r21_approval_v1(
      true,:tenant_id,:valuation_snapshot_id,CAST(:valuation_snapshot_version AS bigint),
      CAST(:valuation_snapshot_sha256 AS char(64)),CAST(:content_sha256 AS char(64)),
      CAST(:market_bytes_sha256 AS char(64)),CAST(:source_roster_sha256 AS char(64)))
""")
_BINDINGS = text("""
    SELECT b.access_kind,b.login_oid,b.login_name,b.tenant_id,r.oid,m.inherit_option,m.set_option,m.admin_option
    FROM dayu_shadow_o16.principal_bindings_v1 b
    JOIN pg_catalog.pg_roles r ON r.rolname=b.login_name
    JOIN pg_catalog.pg_auth_members m ON m.member=r.oid
    ORDER BY b.access_kind
""")
_NATURAL_ROLE = text("""
    SELECT session_user,current_user,pg_catalog.pg_has_role(session_user,:role,'USAGE')
""")
_NATIVE_MARK = text("""
    SELECT tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
           values_sha256,market_bytes_sha256,source_roster_sha256,approved_at,xmin::text
    FROM dayu_platform.staged_r21_mark_approvals_v1 WHERE tenant_id=:tenant_id ORDER BY valuation_snapshot_id
""")
_NATIVE_REFERENCE = text("""
    SELECT tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256,
           manifest_sha256,market_bytes_sha256,source_roster_sha256,approved_at,xmin::text
    FROM dayu_platform.staged_r21_reference_approvals_v1 WHERE tenant_id=:tenant_id ORDER BY data_snapshot_id
""")
_UNIT_DATA = text("""
    SELECT i.data_snapshot_id,i.data_snapshot_version,i.data_snapshot_sha256
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_input_snapshots i USING (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256)
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(:tenant_id,:unit_id,:unit_version,:unit_sha256)
""")
_DEFAULT_SCHEMA_CREATE = text("""
    SELECT EXISTS (
      SELECT FROM pg_catalog.pg_default_acl d
      CROSS JOIN LATERAL pg_catalog.aclexplode(d.defaclacl) a
      WHERE d.defaclrole='postgres'::pg_catalog.regrole AND d.defaclnamespace=0 AND d.defaclobjtype='n'
        AND a.grantee='dayu_platform_app'::pg_catalog.regrole AND a.privilege_type='CREATE'
    )
""")
_ARTIFACT_KEY = """
    tenant_id=:tenant_id AND artifact_id=CAST(:artifact_id AS uuid)
    AND artifact_version=:artifact_version AND artifact_content_sha256=:artifact_content_sha256
"""
_ARTIFACT_BYTES = text(f"""
    SELECT inline_bytes,producer_receipt_bytes FROM dayu_platform.quant_artifacts WHERE {_ARTIFACT_KEY}
""")
_INSTALL_ABSENCE = text("""
    SELECT pg_catalog.to_regclass('dayu_platform.staged_r21_mark_approvals_v1'),
           pg_catalog.to_regclass('dayu_platform.staged_r21_reference_approvals_v1'),
           pg_catalog.to_regclass('dayu_shadow_o16.principal_bindings_v1'),
           pg_catalog.to_regrole('dayu_r21_approval_executor'),
           pg_catalog.to_regrole('dayu_r21_approval_writer'),
           pg_catalog.to_regrole('dayu_o16_cohort_executor')
""")
_INSTALL_MARKER = text("""
    SELECT pg_catalog.obj_description(pg_catalog.to_regnamespace(:schema),'pg_namespace')
""")
_O16_UNARMED = text("""
    SELECT pg_catalog.to_regnamespace('dayu_fill_control'),
           pg_catalog.to_regrole('dayu_o16_capture_writer'),
           EXISTS (
               SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
               WHERE (n.nspname='dayu_platform' AND strpos(p.proname::text,'_materialize_staged_o16_')=1)
                  OR (n.nspname='dayu_shadow_o16' AND p.proname IN ('materialize_cohort_v1','read_cohort_v1'))
           ),
           EXISTS (
               SELECT FROM pg_catalog.pg_trigger
               WHERE tgrelid='dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regclass
                 AND tgname='bind_fill_request_config_v1'
           ),
           pg_catalog.has_schema_privilege(:login,'dayu_shadow_o16','USAGE'),
           pg_catalog.has_schema_privilege(:login,'dayu_shadow_o16','CREATE'),
           pg_catalog.has_any_column_privilege(
               :login,'dayu_platform.baseline_allocation_batches','SELECT,INSERT,UPDATE,REFERENCES'),
           pg_catalog.has_any_column_privilege(
               :login,'dayu_platform.baseline_allocation_lines','SELECT,INSERT,UPDATE,REFERENCES'),
           pg_catalog.has_table_privilege(:login,'dayu_platform.baseline_allocation_batches','DELETE,TRUNCATE,TRIGGER'),
           pg_catalog.has_table_privilege(:login,'dayu_platform.baseline_allocation_lines','DELETE,TRUNCATE,TRIGGER')
""")
_SLOT = text(f"""
    SELECT decision_slot_id FROM dayu_platform.quant_decision_slots WHERE
    {' AND '.join(f'{column}=:{column}' for column in phase._UNIT_KEY)} AND arm_code='Q0'
""")


@dataclass(frozen=True, slots=True)
class _Member:
    """合成单元的原物理身份及两个独立待审核来源。"""

    unit: Row
    slot_id: UUID | None
    mark: R21MarkFixture
    reference: R21ReferenceFixture

    def approval(self, *, reference: bool) -> Row:
        """生成声明的审核摘要和确切单元键。返回 CLI/SQL 可用参数，形状不匹配时失败。"""
        expected = self.reference if reference else self.mark
        raw = self.reference.manifest if reference else self.mark.values
        return {
            **{field: self.unit[field] for field in ("tenant_id", "unit_id", "unit_version", "unit_sha256")},
            "decision_slot_id": self.slot_id if reference else None,
            "content_sha256": sha256(raw).hexdigest(), "market_bytes_sha256": expected.market_bytes_sha256,
            "source_roster_sha256": expected.source_roster_sha256,
        }


def _run(module: str, dsn_key: str, dsn: str, args: list[str]) -> CompletedProcess[str]:
    """用单独实际 Python 进程与明确 DSN 执行命令。返回子进程状态，启动失败或超时时传播异常。"""
    return run(
        [executable, "-B", "-m", module, *args], stdin=DEVNULL, capture_output=True, text=True, timeout=120,
        env={"PATH": environ.get("PATH", defpath), "PYTHONDONTWRITEBYTECODE": "1",
             dsn_key: dsn},
    )


def _login(admin: Engine, name: str) -> Engine:
    """为此合成库建立独立低权限 LOGIN 和独立连接配置。数据库拒绝创建时传播异常。"""
    password = token_hex(24)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE ROLE "{name}" LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION '
            f"NOBYPASSRLS PASSWORD '{password}'",
        )
    return create_engine(admin.url.set(username=name, password=password), poolclass=NullPool, hide_parameters=True)


def _install(
    admin: Engine, database: str, archive_root: Path, tenant: UUID, reviewer: str, runner: str,
) -> CompletedProcess[str]:
    """针对隔离库、已配登录和真实租户启动 P2 安装器。返回进程结果，失败不隐瞒退出状态。"""
    return _run("utils.install_shadow_o16_cohort", "DAYU_SHADOW_O16_COHORT_INSTALL_DSN",
                admin.url.render_as_string(hide_password=False), [
        "--database", database, "--archive-root", str(archive_root), "--tenant-id", str(tenant),
        "--r21-reviewer", reviewer, "--o16-runner", runner,
    ])


def _install_output(result: CompletedProcess[str]) -> str:
    """核验成功安装的唯一摘要行并返回摘要。进程失败、意外格式或摘要非法时抛断言。"""
    assert result.returncode == 0, "O16 cohort installer rejected a valid synthetic database"
    assert result.stdout == f"{_INSTALL_PREFIX} {_INSTALL_SOURCE_SHA256}\n"
    return _INSTALL_SOURCE_SHA256


def _assert_cli_refused(result: CompletedProcess[str]) -> None:
    """核验 CLI 拒绝并且没有成功标记或回执，进程表现失配时失败。"""
    assert result.returncode == 2 and result.stdout == ""


def _assert_install_absence(cold: Engine, *, partial: bool) -> None:
    """以独立连接检查拒绝后的新目录，触发额外写入时失败。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        assert conn.execute(_INSTALL_ABSENCE).one() == (None,) * 6
        present = conn.execute(text("SELECT to_regnamespace(:schema) IS NOT NULL"),
                               {"schema": _INSTALL_SCHEMA}).scalar_one()
        assert present is partial
        assert conn.execute(_INSTALL_MARKER, {"schema": _INSTALL_SCHEMA}).scalar_one() is None


def _approval_cli(engine: Engine, params: Row, *, reference: bool, dsn_override: str | None = None) -> CompletedProcess[str]:
    """以真实审核登录调用生产命令。返回进程结果，参数键或执行器失配时失败。"""
    args = ["approve-reference" if reference else "approve-mark"]
    for name in ("tenant_id", "unit_id", "unit_version", "unit_sha256", "content_sha256",
                 "market_bytes_sha256", "source_roster_sha256"):
        args += ["--" + name.replace("_", "-"), str(params[name])]
    if reference and (slot := params["decision_slot_id"]) is not None:
        args += ["--decision-slot-id", str(slot)]
    return _run(_REVIEW_MODULE, _REVIEW_DSN, dsn_override or engine.url.render_as_string(hide_password=False), args)


def _observed_approvals(cold: Engine, tenant: UUID) -> tuple[tuple[tuple[SqlScalar, ...], ...], ...]:
    """以新物理只读事务返回两张原表的精确行和 xmin。后端发生错误时传播异常。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        assert conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
        return tuple(tuple(tuple(row) for row in conn.execute(stmt, {"tenant_id": tenant}))
                     for stmt in (_NATIVE_MARK, _NATIVE_REFERENCE))


def _expect_unwritten(cold: Engine, tenant: UUID) -> None:
    """核验指定租户无原审批行。发现意外审批记录时失败。"""
    assert _observed_approvals(cold, tenant) == ((), ())


def _stage_cohort(
    admin: Engine, tenant: UUID, monkeypatch: pytest.MonkeyPatch,
) -> tuple[tuple[_Member, ...], tuple[_Member, ...]]:
    """使用原生产者、规范市场及 C13 守卫构造完整三成员批次和独立坏覆盖批。父链失配时失败。"""
    with admin.begin() as conn:
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    opens = now.astimezone(timezone.utc) + timedelta(minutes=2)
    if (opens + timedelta(seconds=3)).date() != opens.date():
        opens = opens.replace(hour=0, minute=0, second=10, microsecond=0) + timedelta(days=1)
    cutoff = opens.replace(hour=16, minute=0, second=1, microsecond=0) - timedelta(days=1)
    securities = (uuid4(), uuid4(), uuid4())
    weights = tuple(zip(sorted(securities), (0, 300_000, 0), strict=True))
    policy, _, _ = policy_fixture._commit_policy(
        admin, tenant, cutoff, opens, monkeypatch, forward_reference=True, security_weights=weights,
    )
    markets = tuple(prepare_native_buy_market(admin, policy, security_id=security) for security in securities)
    marks = tuple(stage_r21_market_mark(admin, market) for market in markets)
    references = tuple(stage_r21_prior_close(admin, market, price_minor=price, absent=absent)
                       for market, price, absent in zip(markets, (100, 0, 200), (False, False, True), strict=True))
    # 同一真实证券、原父链和确切审核摘要，只有覆盖/资格与预期冲突。
    covered_without_price = stage_r21_prior_close(admin, markets[0], absent=True)
    undercovered = stage_r21_prior_close(admin, markets[2], absent=True, incomplete_coverage=True)
    population = parents.plan_native_buy_population()
    arms: tuple[Row, ...] = tuple({
        **phase._arm({}), "arm_code": arm, "cost_allocation_weight_ppm": 1_000_000 if arm == "Q0" else 0,
    } for arm in o11._ARMS)
    first_ref = references[0]
    _, unit = parents.attach_native_buy_policy_parents(
        admin, policy, securities[0], market_quote=markets[0].quote, population=population, planned_arms=arms,
        valuation_selection=marks[0].values, reference_selection=(first_ref.artifact, first_ref.manifest),
        persist_unit=False,
    )
    assert isinstance(window_text := markets[0].window["execution_window_id"], str)
    slots: dict[str, Row] = {
        arm: {
            **{key: unit[key] for key in phase._UNIT_KEY}, "arm_id": row["arm_id"],
            "arm_code": arm, "decision_slot_id": uuid4(), "execution_window_id": UUID(window_text),
            "slot_policy_sha256": phase._named_digest(f"r21-fixture-{arm}"),
            "slot_sha256": population.slot_sha256[arm], "created_at": unit["created_at"],
        } for arm, row in zip(o11._ARMS, arms, strict=True)
    }
    template: Row = {
        **{key: unit[key] for key in phase._BATCH_KEY}, "batch_cutoff_at": unit["created_at"],
        "execution_state": "OPEN", "ineligible_finalization_state": "DRAFT",
        "execution_row_version": 0, "ineligible_finalization_row_version": 0, "created_at": unit["created_at"],
    }
    all_members: list[tuple[_Member, ...]] = []
    with admin.begin() as conn:
        v6._tenant(conn, {"tenant": tenant})
        for selected in (references, (covered_without_price, references[1], undercovered)):
            parent_keys: dict[UUID, Row] = {}
            for market, mark, reference in zip(markets, marks, selected, strict=True):
                stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                assert isinstance(stamp, datetime)
                parent_keys[market.security_id] = {
                    **parents._seed_unit_evidence_parents(
                        conn, market.quote, tenant, market.security_id, "USD", stamp,
                        quote_knowledge=parents._quote_knowledge(policy, market.quote),
                        assessment_funding=None, retained_evidence=None, valuation_selection=mark.values,
                        reference_selection=(reference.artifact, reference.manifest),
                    ),
                    "created_at": stamp,
                }
            batch, _ = original._stage_mixed_inputs(
                conn, unit, template, securities=securities, source_keys_by_security=parent_keys,
                ineligible_reason="REFERENCE_QUOTE_MISSING", unit_and_slots=(unit, slots),
            )
            heads = tuple(dict(row) for row in conn.execute(text(f"""
                SELECT * FROM dayu_platform.quant_experiment_units
                WHERE {' AND '.join(f'{key}=:{key}' for key in phase._BATCH_KEY)} ORDER BY unit_ordinal
            """), batch).mappings())
            assert [head["security_id"] for head in heads] == list(securities)
            assert [head["eligibility_result"] for head in heads] == ["ELIGIBLE", "ELIGIBLE", "INELIGIBLE"]
            all_members.append(tuple(
                _Member(head, conn.execute(_SLOT, head).scalar_one_or_none(), mark, reference)
                for head, mark, reference in zip(heads, marks, selected, strict=True)
            ))
    good, bad = all_members
    return good, bad


def _assert_committed(
    result: CompletedProcess[str], cold: Engine, member: _Member, *, reference: bool,
) -> tuple[SqlScalar, ...]:
    """用独立只读原表逐字段验证命令回执。返回行及其物理版本，提交证据失配时失败。"""
    assert result.returncode == 0, "native R21 approval CLI failed"
    receipt: JsonValue = loads(result.stdout)
    assert isinstance(receipt, dict) and isinstance(tenant := member.unit["tenant_id"], UUID)
    if reference:
        with cold.begin() as conn:
            conn.exec_driver_sql(_PRECONDITION)
            parent_id, version, parent_sha = conn.execute(_UNIT_DATA, member.unit).one()
    else:
        parent_id, version, parent_sha = (member.unit[f"valuation_snapshot_{part}"] for part in ("id", "version", "sha256"))
    approvals = _observed_approvals(cold, tenant)[int(reference)]
    [physical] = [row for row in approvals if row[:4] == (tenant, parent_id, version, parent_sha)]
    assert (physical[4], physical[5], physical[6]) == tuple(member.approval(reference=reference)[field] for field in (
        "content_sha256", "market_bytes_sha256", "source_roster_sha256",
    ))
    assert isinstance(stamp := physical[7], datetime) and stamp.utcoffset() == timedelta(0)
    assert receipt == {
        "tenant_id": str(tenant), "parent_id": str(parent_id), "parent_version": version, "parent_sha256": parent_sha,
        "content_sha256": physical[4], "market_bytes_sha256": physical[5], "source_roster_sha256": physical[6],
        "approved_at": stamp.isoformat(timespec="microseconds").replace("+00:00", "Z"),
    }
    return physical


def _assert_original_reader(admin: Engine, members: tuple[_Member, ...]) -> None:
    """用原 R21 只读接口验证两个正常参考值和完整缺价分支。来源不符时抛断言。"""
    with admin.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
        for member, expected_price in zip(members, (100, 0, None), strict=True):
            carried = {**member.unit, "tenant": member.unit["tenant_id"], "decision_slot_id": member.slot_id}
            v6._tenant(conn, carried)
            mark = conn.execute(original._R21_MARK, carried).mappings().one()
            ref = conn.execute(original._R21_REFERENCE, carried).mappings().one()
            assert (mark["security_id"], mark["mark_price_minor"], mark["raw_bytes"]) == (
                member.unit["security_id"], 200, member.mark.raw,
            )
            assert (ref["security_id"], ref["reference_price_minor"], ref["reference_at"]) == (
                member.unit["security_id"], expected_price, member.reference.close_at,
            )
            observation: JsonValue = ref["reference_observation"]
            assert isinstance(observation, dict)
            if expected_price is None:
                assert observation["kind"] == "MISSING" and ref["selected_quote"] is None
                assert observation["ineligible_reason"] == "REFERENCE_QUOTE_MISSING"
                assert observation["eligibility_receipt_id"] == str(member.unit["eligibility_receipt_id"])
                assert observation["eligibility_receipt_sha256"] == member.unit["eligibility_receipt_sha256"]
            else:
                assert observation["kind"] == "VALUE" and ref["raw_bytes"] == member.reference.raw


def _refuse(
    engine: Engine, statement: TextClause, inputs: Row, state: str, primary: str | None = None,
    *, rr: bool = True, guc: UUID | None = None,
) -> None:
    """调用原生语句并核验实际错误类别，异常原因或许可结果失配时失败。"""
    candidate = engine.execution_options(isolation_level="REPEATABLE READ") if rr else engine
    with pytest.raises(DBAPIError) as error, candidate.begin() as conn:
        if guc is not None:
            v6._tenant(conn, {"tenant": guc})
        conn.execute(statement, inputs).all()
    cause = error.value.orig
    assert isinstance(cause, Error) and cause.sqlstate == state
    if primary is not None:
        assert cause.diag.message_primary == primary


def _assert_installed_mark_cardinality(cold: Engine) -> None:
    """核对原生已装审批扫描原 reader 全部结果，并对唯一结果再核证券。过滤导致失真时失败。"""
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        body = conn.exec_driver_sql("""
            SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=
                'dayu_shadow_o16._approve_r21_v1(boolean,uuid,uuid,bigint,character,uuid,character,character,character)'
                ::pg_catalog.regprocedure
        """).scalar_one()
    assert isinstance(body, str)
    assert (
        "SELECT r.security_id INTO STRICT verified_security FROM "
        "dayu_platform._read_o16_r21_valuation_marks_v1(p_tenant,p_unit,p_unit_version,p_unit_sha) r;"
    ) in " ".join(body.split())
    assert "verified_security IS DISTINCT FROM source.security_id" in body


def _prove_approval_paths(
    admin: Engine, cold: Engine, reviewer: Engine, outsider: Engine, runner: Engine, tenant: UUID, foreign: UUID,
    members: tuple[_Member, ...], invalid: tuple[_Member, ...],
) -> None:
    """用真实登录测试权限和资格，再提交并重新读回全部合成审批。状态、写入或身份失配时失败。"""
    mark, reference = members[0].approval(reference=False), members[0].approval(reference=True)
    login = reviewer.url.username
    assert isinstance(login, str) and login != runner.url.username
    canary = "synthetic-r21-dsn-secret-canary"
    malformed = _approval_cli(
        reviewer, mark, reference=False, dsn_override=f"postgresql+psycopg://fixture@localhost:{canary}/synthetic",
    )
    _assert_cli_refused(malformed)
    assert canary not in malformed.stderr and "Traceback" not in malformed.stderr
    with reviewer.begin() as conn:
        assert conn.execute(_NATURAL_ROLE, {"role": _REVIEW_ROLE}).one() == (login, login, True)
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        bindings = conn.execute(_BINDINGS).all()
        assert len(bindings) == 2
        for row, principal, access in zip(bindings, (runner, reviewer), ("O16_RUN", "R21_REVIEW"), strict=True):
            assert (row.access_kind, row.login_name, row.tenant_id, row.login_oid) == (
                access, principal.url.username, tenant, row.oid,
            )
            assert (row.inherit_option, row.set_option, row.admin_option) == (True, False, False)

    _refuse(reviewer, _APPROVE_MARK, mark, "25001", "R21_APPROVAL_REQUIRES_REPEATABLE_READ_WRITE", rr=False)
    _refuse(reviewer, _APPROVE_MARK, {**mark, "tenant_id": foreign}, "42501", _DENIED, guc=foreign)
    _refuse(runner, _APPROVE_MARK, mark, "42501", guc=tenant)
    _refuse(reviewer, _PRIVATE_WRITE, {**members[0].unit, **mark}, "42501", guc=tenant)
    _refuse(reviewer, text("SELECT * FROM dayu_shadow_o16.principal_bindings_v1"), {}, "42501", guc=tenant)
    foreign_login = outsider.url.username
    assert isinstance(foreign_login, str)
    for role in ("dayu_platform_app", "dayu_platform_audit", "dayu_platform_system_executor", _REVIEW_ROLE):
        with admin.begin() as conn:
            conn.exec_driver_sql(f'GRANT {role} TO "{foreign_login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
        _refuse(outsider, _APPROVE_MARK, mark, "42501", _DENIED if role == _REVIEW_ROLE else None, guc=tenant)
        with admin.begin() as conn:
            conn.exec_driver_sql(f'REVOKE {role} FROM "{foreign_login}"')
    for field in ("content_sha256", "market_bytes_sha256", "source_roster_sha256"):
        _refuse(reviewer, _APPROVE_MARK, {**mark, field: "f" * 64}, "23514", _INVALID_MARK)
    for slot in (None, members[1].slot_id):
        _refuse(reviewer, _APPROVE_REFERENCE, {**reference, "decision_slot_id": slot}, "23514", _INVALID_REFERENCE)
    for rejected in (invalid[0], invalid[-1]):
        _refuse(reviewer, _APPROVE_REFERENCE, rejected.approval(reference=True), "23514", _INVALID_REFERENCE)
    _expect_unwritten(cold, tenant)
    _expect_unwritten(cold, foreign)

    first = _approval_cli(reviewer, mark, reference=False)
    first_row = _assert_committed(first, cold, members[0], reference=False)
    before_disable = _observed_approvals(cold, tenant)
    with admin.begin() as conn:
        assert conn.execute(_SET_STATUS, {"tenant": tenant, "status": "disabled"}).rowcount == 1
    _refuse(reviewer, _APPROVE_MARK, members[1].approval(reference=False), "42501", _DENIED, guc=tenant)
    _refuse(reviewer, _APPROVE_REFERENCE, reference, "42501", _DENIED, guc=tenant)
    _refuse(reviewer, _APPROVE_MARK, mark, "42501", _DENIED, guc=tenant)
    assert _observed_approvals(cold, tenant) == before_disable
    with admin.begin() as conn:
        assert conn.execute(_SET_STATUS, {"tenant": tenant, "status": "active"}).rowcount == 1
        conn.exec_driver_sql(f'REVOKE {_REVIEW_ROLE} FROM "{login}"')
    _refuse(reviewer, _APPROVE_MARK, members[1].approval(reference=False), "42501", guc=tenant)
    assert _observed_approvals(cold, tenant) == before_disable
    with admin.begin() as conn:
        conn.exec_driver_sql(f'GRANT {_REVIEW_ROLE} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
    with reviewer.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, {"tenant": foreign})
        assert conn.execute(_APPROVE_MARK, mark).one()[7] == first_row[7]

    for member in members:
        for is_reference in (False, True):
            params = member.approval(reference=is_reference)
            created = _approval_cli(reviewer, params, reference=is_reference)
            physical = _assert_committed(created, cold, member, reference=is_reference)
            replayed = _approval_cli(reviewer, params, reference=is_reference)
            assert _assert_committed(replayed, cold, member, reference=is_reference) == physical
            assert replayed.stdout == created.stdout
    durable = _observed_approvals(cold, tenant)
    assert tuple(map(len, durable)) == (3, 3) and first_row in durable[0]
    _expect_unwritten(cold, foreign)
    _assert_original_reader(cold, members)
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        for table in ("baseline_allocation_batches", "baseline_allocation_lines"):
            assert conn.exec_driver_sql(f"SELECT count(*) FROM dayu_platform.{table}").scalar_one() == 0


def _replace_synthetic_artifact_bytes(
    admin: Engine, key: Row, column: Literal["inline_bytes", "producer_receipt_bytes"], raw: bytes,
) -> None:
    """只在独占测试库提交精确原工件的故障字节，提交前恢复原 ALWAYS 守卫。写入错误时传播异常。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_artifacts DISABLE TRIGGER tr_q002_storage_v1")
        assert conn.execute(text(f"""
            UPDATE dayu_platform.quant_artifacts SET {column}=:raw WHERE {_ARTIFACT_KEY}
        """), {**key, "raw": raw}).rowcount == 1
        conn.exec_driver_sql("ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER tr_q002_storage_v1")


def _artifact_identity(tenant: UUID, source: dict[str, JsonValue]) -> Row:
    """从原持久引用提取物理全键，身份字段不完整或形状异常时失败。"""
    id_, version, digest = (source[name] for name in ("artifact_id", "artifact_version", "artifact_content_sha256"))
    assert isinstance(id_, str) and type(version) is int and isinstance(digest, str)
    return {"tenant_id": tenant, "artifact_id": id_, "artifact_version": version, "artifact_content_sha256": digest}


def _assert_native_market_drift(admin: Engine, cold: Engine, reviewer: Engine, tenant: UUID, member: _Member) -> None:
    """在独占库分别改变实际行情字节、生产回执和 roster 父字节。读写或校验失配时失败。"""
    key = _artifact_identity(tenant, member.mark.identity)
    with cold.begin() as conn:
        conn.exec_driver_sql(_PRECONDITION)
        market_raw, market_receipt = conn.execute(_ARTIFACT_BYTES, key).one()
        assert isinstance(market_raw, bytes) and isinstance(market_receipt, bytes)
        market: JsonValue = loads(market_raw)
        assert isinstance(market, dict) and isinstance(sources := market["sources"], dict)
        assert isinstance(entries := sources["sources"], list) and isinstance(source := entries[0], dict)
        parent_key = _artifact_identity(tenant, source)
        parent_raw = conn.execute(_ARTIFACT_BYTES, parent_key).one().inline_bytes
        assert isinstance(parent_raw, bytes)
    fields: tuple[tuple[Row, Literal["inline_bytes", "producer_receipt_bytes"], bytes], ...] = (
        (key, "inline_bytes", market_raw),
        (key, "producer_receipt_bytes", market_receipt),
        (parent_key, "inline_bytes", parent_raw),
    )
    approval = member.approval(reference=False)
    durable = _observed_approvals(cold, tenant)
    for identity, column, raw in fields:
        mutated = raw + b" "
        _replace_synthetic_artifact_bytes(admin, identity, column, mutated)
        try:
            with cold.begin() as conn:
                conn.exec_driver_sql(_PRECONDITION)
                assert conn.execute(_ARTIFACT_BYTES, identity).mappings().one()[column] == mutated
            _refuse(reviewer, _APPROVE_MARK, approval, "23514")
            assert _observed_approvals(cold, tenant) == durable
        finally:
            _replace_synthetic_artifact_bytes(admin, identity, column, raw)
    _assert_committed(_approval_cli(reviewer, approval, reference=False), cold, member, reference=False)
    assert _observed_approvals(cold, tenant) == durable


def _assert_binding_identity_faults(admin: Engine, cold: Engine, reviewer: Engine, tenant: UUID, mark: Row) -> None:
    """提交隔离缺绑及同名异 OID 后验证拒绝。审批行或物理版本改变时失败。"""
    durable = _observed_approvals(cold, tenant)
    login = reviewer.url.username
    assert isinstance(login, str)
    with admin.begin() as conn:
        original_oid = conn.execute(text("""
            DELETE FROM dayu_shadow_o16.principal_bindings_v1
            WHERE access_kind='R21_REVIEW' AND login_name=:login RETURNING login_oid
        """), {"login": login}).scalar_one()
        assert isinstance(original_oid, int)
    _refuse(reviewer, _APPROVE_MARK, mark, "42501", _DENIED, guc=tenant)
    assert _observed_approvals(cold, tenant) == durable
    retired = f"dayu_r21_retired_{uuid4().hex}"
    with admin.begin() as conn:
        conn.execute(text("""
            INSERT INTO dayu_shadow_o16.principal_bindings_v1(access_kind,login_oid,login_name,tenant_id)
            VALUES ('R21_REVIEW',CAST(:oid AS oid),:login,:tenant)
        """), {"oid": original_oid, "login": login, "tenant": tenant})
        conn.exec_driver_sql(f'ALTER ROLE "{login}" RENAME TO "{retired}"')
    replacement = _login(admin, login)
    try:
        with admin.begin() as conn:
            conn.exec_driver_sql(f'GRANT {_REVIEW_ROLE} TO "{login}" WITH INHERIT TRUE, SET FALSE, ADMIN FALSE')
        with replacement.begin() as conn:
            assert conn.execute(_NATURAL_ROLE, {"role": _REVIEW_ROLE}).one() == (login, login, True)
            assert conn.exec_driver_sql("SELECT oid FROM pg_catalog.pg_roles WHERE rolname=session_user").scalar_one() != (
                original_oid
            )
        _refuse(replacement, _APPROVE_MARK, mark, "42501", _DENIED, guc=tenant)
        assert _observed_approvals(cold, tenant) == durable
    finally:
        replacement.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f'DROP ROLE "{login}"')
            conn.exec_driver_sql(f'ALTER ROLE "{retired}" RENAME TO "{login}"')


def test_shadow_r21_approval_cli_commits_original_cohort_and_rejects_wrong_scope(
    empty_research_pg: tuple[research.PlatformCluster, Engine, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """实际运行原研究/P1/P2 安装和 R21 CLI，验证六件审批及 protected 拒绝。安装或回读异常时失败。"""
    _, admin, database = empty_research_pg
    archive = research._archive_root()
    tenant, foreign = uuid4(), uuid4()
    cold = create_engine(admin.url, poolclass=NullPool, hide_parameters=True)
    try:
        predecessor = research._run_installer(admin, database, archive)
        assert predecessor.returncode == 0 and predecessor.stdout == p1._RESEARCH_INSTALL_OUTPUT
        p1._checked_install_stdout(p1._launch(admin, database, archive))
        review_login, runner_login, foreign_login = (f"dayu_r21_{role}_{uuid4().hex}" for role in ("review", "run", "other"))
        reviewer = _login(admin, review_login)
        runner = _login(admin, runner_login)
        outsider = _login(admin, foreign_login)
        try:
            with admin.begin() as conn:
                for organization in (tenant, foreign):
                    conn.execute(_ACTIVE_ORG, {"tenant": organization, "slug": f"r21-{organization.hex}"})
            with cold.begin() as conn:
                conn.exec_driver_sql(_PRECONDITION)
                old_p1_marker = conn.execute(_INSTALL_MARKER, {"schema": "dayu_o08_stage"}).scalar_one()
                old_catalog = p1._preserved_research_catalog(conn)
            _assert_cli_refused(_install(admin, database, tmp_path, tenant, review_login, runner_login))
            _assert_install_absence(cold, partial=False)
            with admin.begin() as conn:
                conn.exec_driver_sql(f"CREATE SCHEMA {_INSTALL_SCHEMA}")
            _assert_cli_refused(_install(admin, database, archive, tenant, review_login, runner_login))
            _assert_install_absence(cold, partial=True)
            with admin.begin() as conn:
                conn.exec_driver_sql(f"DROP SCHEMA {_INSTALL_SCHEMA}")
            with admin.begin() as conn:
                assert conn.execute(_DEFAULT_SCHEMA_CREATE).scalar_one() is False
                conn.exec_driver_sql("ALTER DEFAULT PRIVILEGES FOR ROLE postgres GRANT CREATE ON SCHEMAS TO dayu_platform_app")
            try:
                unexpected_acl = _install(admin, database, archive, tenant, review_login, runner_login)
                _assert_cli_refused(unexpected_acl)
                assert unexpected_acl.stderr == "R21 专用命名空间权属或权限不符\n"
                _assert_install_absence(cold, partial=False)
                with cold.begin() as conn:
                    conn.exec_driver_sql(_PRECONDITION)
                    assert conn.execute(_DEFAULT_SCHEMA_CREATE).scalar_one() is True
                    assert p1._preserved_research_catalog(conn) == old_catalog
            finally:
                with admin.begin() as conn:
                    conn.exec_driver_sql(
                        "ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE CREATE ON SCHEMAS FROM dayu_platform_app",
                    )
                    assert conn.execute(_DEFAULT_SCHEMA_CREATE).scalar_one() is False
            first = _install_output(_install(admin, database, archive, tenant, review_login, runner_login))
            with cold.begin() as conn:
                conn.exec_driver_sql(_PRECONDITION)
                p2_marker = conn.execute(_INSTALL_MARKER, {"schema": _INSTALL_SCHEMA}).scalar_one()
                assert isinstance(p2_marker, str) and p2_marker.startswith(f"{_MARKER_PREFIX}:")
                assert first in p2_marker.split(":")
            _assert_cli_refused(_install(admin, database, archive, foreign, review_login, runner_login))
            assert _install_output(_install(admin, database, archive, tenant, review_login, runner_login)) == first
            with cold.begin() as conn:
                conn.exec_driver_sql(_PRECONDITION)
                assert conn.execute(_INSTALL_MARKER, {"schema": "dayu_o08_stage"}).scalar_one() == old_p1_marker
                assert conn.execute(_INSTALL_MARKER, {"schema": _INSTALL_SCHEMA}).scalar_one() == p2_marker
                assert conn.execute(_O16_UNARMED, {"login": runner_login}).one() == (
                    None, None, False, False, True, False, False, False, False, False,
                )
                assert p1._preserved_research_catalog(conn) == old_catalog
            _assert_installed_mark_cardinality(cold)
            members, invalid = _stage_cohort(admin, tenant, monkeypatch)
            _prove_approval_paths(admin, cold, reviewer, outsider, runner, tenant, foreign, members, invalid)
            _assert_native_market_drift(admin, cold, reviewer, tenant, members[0])
            _assert_binding_identity_faults(admin, cold, reviewer, tenant, members[0].approval(reference=False))
        finally:
            reviewer.dispose()
            outsider.dispose()
            runner.dispose()
    finally:
        cold.dispose()
