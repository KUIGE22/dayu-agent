"""重算首笔 BUY 的 C0 摘要，供原生来源读取方在同一快照内使用。"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from json import loads
from typing import TypeAlias
from uuid import UUID

from sqlalchemy import Connection, text

from dayu.contracts.agent_canonical_json import CanonicalInteger, CanonicalRecord, CanonicalValue
from dayu.investment.domain.native_proposal_constructor import (
    PopulationLineInputV1,
    construct_proposal_v1,
    construct_risk_content_v1,
    construct_treatment_content_v1,
)

NativeValue: TypeAlias = str | int | bool | Decimal | UUID | None
NativeRecord: TypeAlias = Mapping[str, NativeValue]

_SCOPE = (
    "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256",
    "decision_batch_id", "decision_batch_version", "decision_batch_sha256",
    "arm_id", "arm_code", "portfolio_id", "portfolio_version", "portfolio_sha256",
    "baseline_allocation_batch_id", "baseline_version", "baseline_sha256",
)
_MEMBER = ("unit_id", "unit_version", "unit_sha256", "candidate_id", "security_id")
_POLICY = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_PROPOSAL_POLICY = ("proposal_policy_sha256", "reducer_version")
_COUNTS = ("fallback_count", "cancelled_count", "failed_closed_count", "ineligible_count")
_RISK_INPUT = ("lot_size", "portfolio_snapshot_sha256", "market_snapshot_sha256", "risk_policy_sha256")
_ERROR = "SHADOW_BUY_DIGEST_MISMATCH"
_LIFECYCLE_COLUMNS = {"created_at", "sealed_at"}
_READ_DIGEST_INPUT = text(f"""
    SELECT pg_catalog.to_json(p)::text AS proposal,
           pg_catalog.to_json(l)::text AS line,
           pg_catalog.to_json(v)::text AS risk,
           pg_catalog.to_json(t)::text AS treatment,
           pg_catalog.to_json(baseline)::text AS baseline,
           pg_catalog.to_json(member)::text AS baseline_line
    FROM dayu_shadow_execution._read_single_buy_population_v1(:tenant, :request) AS resolved
    CROSS JOIN LATERAL (SELECT (resolved.proposal).*) AS p
    CROSS JOIN LATERAL (SELECT (resolved.line).*) AS l
    CROSS JOIN LATERAL (SELECT (resolved.risk).*) AS v
    JOIN dayu_platform.treatment_lines AS t ON
        ROW({", ".join(f"t.{key}" for key in (*_SCOPE, *_MEMBER))},
            t.baseline_line_ordinal, t.baseline_line_sha256,
            t.treatment_line_id, t.treatment_line_version, t.treatment_line_sha256) =
        ROW({", ".join(f"l.{key}" for key in (*_SCOPE, *_MEMBER))},
            l.baseline_line_ordinal, l.baseline_line_sha256,
            l.treatment_line_id, l.treatment_line_version, l.treatment_line_sha256)
    JOIN dayu_platform.baseline_allocation_batches AS b
        ON ROW({", ".join(f"b.{key}" for key in _SCOPE)}) = ROW({", ".join(f"p.{key}" for key in _SCOPE)})
    JOIN dayu_platform.quant_policy_snapshots AS policy ON
        (policy.tenant_id, policy.policy_snapshot_id, policy.policy_snapshot_version, policy.policy_snapshot_sha256) =
        (b.tenant_id, b.policy_snapshot_id, b.policy_snapshot_version, b.policy_snapshot_sha256)
    JOIN dayu_platform.baseline_allocation_lines AS m
        ON ROW({", ".join(f"m.{key}" for key in _SCOPE)}) = ROW({", ".join(f"b.{key}" for key in _SCOPE)})
    CROSS JOIN LATERAL (
        SELECT {", ".join(f"b.{key}" for key in (*_SCOPE, *_POLICY, "expected_line_count"))}
    ) AS baseline
    CROSS JOIN LATERAL (
        SELECT {", ".join(f"m.{key}" for key in (*_SCOPE, *_MEMBER, "line_ordinal", "line_sha256",
                                                  "current_quantity", "baseline_target_quantity"))}
    ) AS member
    WHERE b.state='SEALED' AND policy.state='SEALED'
    LIMIT 2
""")


@dataclass(frozen=True, slots=True)
class BuyDigestRows:
    """同一 PostgreSQL 快照中的六条摘要输入行，保留其原生 JSON 字节。"""

    proposal: str
    line: str
    risk: str
    treatment: str
    baseline: str
    baseline_line: str


def _value(value: NativeValue) -> CanonicalValue:
    """将已读取的数据库原生值转为 C0 值，非整数或非有限数值抛 ValueError。"""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise ValueError(_ERROR)
        return CanonicalInteger(str(int(value)))
    if type(value) is int:
        return CanonicalInteger(str(value))
    if value is None or isinstance(value, (str, bool)):
        return value
    raise ValueError(_ERROR)


def _project(row: NativeRecord) -> CanonicalRecord:
    """参数为去除原生摘要及生命周期字段后的闭合行，返回 UTF-8 键顺序的 C0 记录。"""
    return CanonicalRecord(tuple((key, _value(row[key])) for key in sorted(row, key=str.encode)))


def _decode(raw: str) -> dict[str, NativeValue]:
    """把原生行 JSON 解码为精确标量，去掉不参与 C0 的时间列，非标量时拒绝。"""
    payload = loads(raw, parse_float=Decimal)
    if not isinstance(payload, dict):
        raise ValueError(_ERROR)
    result: dict[str, NativeValue] = {}
    for key, value in payload.items():
        if key in _LIFECYCLE_COLUMNS:
            continue
        if value is not None and not isinstance(value, (str, bool, int, Decimal)):
            raise ValueError(_ERROR)
        result[key] = value
    return result


def read_and_verify_single_buy_digests(connection: Connection, tenant: UUID, request: UUID) -> BuyDigestRows:
    """在已授权 owner 事务中按持久请求读取并重算六条同快照原生行。

    返回核对后的行字节。人口或摘要失配抛 ValueError，数据库拒绝由调用方处理。
    """
    rows = connection.execute(_READ_DIGEST_INPUT, {"tenant": tenant, "request": request}).fetchmany(2)
    if len(rows) != 1:
        raise ValueError(_ERROR)
    return verify_single_buy_digest_rows(BuyDigestRows(*rows[0]))


def verify_single_buy_digest_rows(rows: BuyDigestRows) -> BuyDigestRows:
    """参数为同一快照中的六条原生行字节。重算 C0 摘要，失配抛 ValueError。

    由调用者在原事务内确认读取权限及锁。校验成功后返回原字节。
    """
    try:
        _verify_single_buy_digests(
            proposal=_decode(rows.proposal), line=_decode(rows.line), treatment=_decode(rows.treatment),
            risk=_decode(rows.risk), baseline=_decode(rows.baseline), baseline_line=_decode(rows.baseline_line),
        )
    except (KeyError, ValueError) as error:
        raise ValueError(_ERROR) from error
    return rows


def _verify_single_buy_digests(
    *,
    proposal: NativeRecord,
    line: NativeRecord,
    treatment: NativeRecord,
    risk: NativeRecord,
    baseline: NativeRecord,
    baseline_line: NativeRecord,
) -> None:
    """参数为同一数据库快照内的 Q40/Q41/Q65/Q42/Q22 及独立 Q23 单行人口。

    校验父级、数量和 C0 摘要。任何结构或摘要失配抛 ValueError。来源签名和锁由调用者验证。
    """
    if (
        baseline["expected_line_count"] != 1 or proposal["expected_line_count"] != 1
        or any(proposal[key] != 0 for key in _COUNTS)
        or any(baseline[key] != proposal[key] or baseline_line[key] != proposal[key] for key in _SCOPE)
        or any(baseline_line[key] != line[key] for key in (*_MEMBER, "current_quantity", "baseline_target_quantity"))
        or treatment["treated_target_quantity"] != line["proposed_target_quantity"]
    ):
        raise ValueError(_ERROR)

    anchor = {key: proposal[key] for key in (*_SCOPE, *_PROPOSAL_POLICY)}
    anchor.update((key, baseline[key]) for key in _POLICY)
    seed = {key: proposal[key] for key in (*_SCOPE, *_PROPOSAL_POLICY, *_COUNTS, "proposal_id", "proposal_version")}
    member = {key: baseline_line[key] for key in (*_SCOPE[-3:], *_MEMBER)}
    member.update(baseline_line_ordinal=baseline_line["line_ordinal"], baseline_line_sha256=baseline_line["line_sha256"])
    treatment_content = _project({key: value for key, value in treatment.items() if key != "treatment_line_sha256"})
    if construct_treatment_content_v1(treatment_content).sha256 != treatment["treatment_line_sha256"]:
        raise ValueError(_ERROR)
    entry = PopulationLineInputV1(
        treatment_content,
        _project({key: value for key, value in line.items() if key not in {"line_sha256", "proposal_sha256"}}),
        _project({key: risk[key] for key in _RISK_INPUT}),
    )
    checked = construct_proposal_v1(_project(anchor), _project(seed), (_project(member),), (entry,))
    if (
        checked.ordered_lines[0].sha256 != line["line_sha256"]
        or checked.input_fingerprint.sha256 != proposal["input_fingerprint"]
        or checked.manifests.units.sha256 != proposal["unit_manifest_root_sha256"]
        or checked.manifests.securities.sha256 != proposal["security_manifest_root_sha256"]
        or checked.manifests.baseline_treatment.sha256 != proposal["baseline_treatment_root_sha256"]
        or checked.manifests.lines.sha256 != proposal["proposal_line_root_sha256"]
        or checked.proposal.sha256 != proposal["proposal_sha256"]
        or line["proposal_sha256"] != proposal["proposal_sha256"]
    ):
        raise ValueError(_ERROR)
    risk_content = _project({key: value for key, value in risk.items() if key != "verdict_sha256"})
    if construct_risk_content_v1(risk_content, proposal=checked).sha256 != risk["verdict_sha256"]:
        raise ValueError(_ERROR)
