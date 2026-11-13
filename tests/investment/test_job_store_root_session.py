"""PostgresJobStore 根组织前缀与 setup 资源归属的 CPU 合同测试。"""

from __future__ import annotations

from typing import Never

import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.orm.session import SessionTransaction
from sqlite3 import Cursor

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobInputError, JobRepositoryFailureError
from dayu.investment.storage.postgres_jobs import PostgresJobStore

_TENANT = TenantId("00000000-0000-0000-0000-000000000001")
_SCOPE = Principal(tenant_id=_TENANT, user_id="cpu-user").to_scope()
_ROOT_SQL = "SELECT id::text FROM dayu_platform.organizations"
_CONTROL_FLOW = (KeyboardInterrupt, SystemExit)


class _TrackingSession(Session):
    """记录真实 SQLAlchemy Session 的事务与清理调用。"""

    def __init__(self, bind: Engine) -> None:
        """初始化追踪会话。

        Args:
            bind: 内存 SQLite engine。

        Returns:
            无。

        Raises:
            无。
        """

        super().__init__(bind=bind)
        self.begin_count = 0
        self.rollback_count = 0
        self.close_count = 0
        self.commit_count = 0
        self.begin_fault: BaseException | None = None
        self.rollback_fault: BaseException | None = None
        self.close_fault: BaseException | None = None

    def begin(self, nested: bool = False) -> SessionTransaction:
        """记录并开始真实 Session 事务。

        Args:
            nested: 是否开启嵌套事务。

        Returns:
            已开启的 SQLAlchemy 事务。

        Raises:
            BaseException: SQLite 或父类事务初始化失败时传播。
        """

        self.begin_count += 1
        if self.begin_fault is not None:
            raise self.begin_fault
        return super().begin(nested=nested)

    def rollback(self) -> None:
        """记录 rollback，并按用例注入故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 预设故障或父类 rollback 失败时抛出。
        """

        self.rollback_count += 1
        if self.rollback_fault is not None:
            raise self.rollback_fault
        super().rollback()

    def close(self) -> None:
        """记录 close，并按用例注入故障。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 预设故障或父类 close 失败时抛出。
        """

        self.close_count += 1
        if self.close_fault is not None:
            raise self.close_fault
        super().close()

    def commit(self) -> None:
        """记录并提交事务。

        Args:
            无。

        Returns:
            无。

        Raises:
            BaseException: 父类 commit 失败时传播。
        """

        self.commit_count += 1
        super().commit()


class _ExposedStore(PostgresJobStore):
    """只为 CPU 合同测试显式暴露受保护 setup 边界。"""

    def open_session(self, scope: TenantScope) -> tuple[Session, TenantId]:
        """调用真实受保护 setup 实现。

        Args:
            scope: 租户范围。

        Returns:
            租户根验证后移交的 Session 与原 TenantId。

        Raises:
            JobInputError: scope 非法时抛出。
            JobRepositoryFailureError: setup 或根行验证失败时抛出。
            KeyboardInterrupt: setup 或 cleanup 控制流中断时原样传播。
            SystemExit: setup 或 cleanup 控制流退出时原样传播。
        """

        return super()._session(scope)


class _Factory(sessionmaker[Session]):
    """返回固定真实会话并记录工厂调用。"""

    def __init__(self, session: _TrackingSession) -> None:
        """保存要返回的会话。

        Args:
            session: 测试使用的真实追踪会话。

        Returns:
            无。

        Raises:
            无。
        """

        super().__init__()
        self.session = session
        self.calls = 0
        self.fault: BaseException | None = None

    def __call__(self, **local_kw: Never) -> Session:
        """返回同一会话实例。

        Args:
            local_kw: sessionmaker 保留的局部参数；测试不传入参数。

        Returns:
            本工厂保存的真实会话。

        Raises:
            AssertionError: 调用方意外传入工厂参数时抛出。
        """

        self.calls += 1
        if local_kw:
            raise AssertionError("unexpected factory kwargs")
        if self.fault is not None:
            raise self.fault
        return self.session


class _Recorder:
    """将两条 PostgreSQL setup 语句转译为 SQLite 查询并记录顺序。"""

    def __init__(self) -> None:
        """初始化默认 root 身份与故障注入点。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        self.root_value: str | int | None = _TENANT.value
        self.root_fault: BaseException | None = None
        self.guc_fault: BaseException | None = None
        self.guc_value: str | None = _TENANT.value
        self.root_multiple = False
        self.statements: list[str] = []
        self.binds: list[tuple[str, ...]] = []

    def before_cursor_execute(
        self,
        connection: Connection,
        cursor: Cursor,
        statement: str,
        parameters: tuple[str | int | None, ...] | dict[str, str | int | None],
        context: ExecutionContext,
        executemany: bool,
    ) -> tuple[str, tuple[str | int | None, ...] | dict[str, str | int | None]]:
        """记录产品 SQL 并为 SQLite 提供等价标量语句。

        Args:
            connection: 当前 SQLAlchemy connection。
            statement: 产品提交的原始 SQL。
            parameters: SQLAlchemy 绑定参数。
            context: 当前执行上下文。
            executemany: 是否为批量执行。

        Returns:
            交给 SQLite DBAPI 的 SQL 与参数。

        Raises:
            BaseException: 指定阶段注入的故障。
            AssertionError: 未识别的测试 SQL 或租户绑定漂移。
        """

        del connection, cursor, context
        if executemany:
            raise AssertionError("unexpected executemany")
        self.statements.append(statement)
        if isinstance(parameters, dict):
            tenant = parameters.get("tenant_id")
            if tenant != _TENANT.value:
                raise AssertionError("tenant bind changed")
            if not isinstance(tenant, str):
                raise AssertionError("tenant bind must be text")
            self.binds.append((tenant,))
        elif parameters:
            if len(parameters) != 1 or not isinstance(parameters[0], str):
                raise AssertionError("tenant bind must be one text value")
            self.binds.append((parameters[0],))
        else:
            raise AssertionError("missing tenant bind")
        if "set_config" in statement:
            if self.guc_fault is not None:
                raise self.guc_fault
            return "SELECT ?", (self.guc_value,)
        if statement.startswith(_ROOT_SQL):
            if self.root_fault is not None:
                raise self.root_fault
            if self.root_multiple:
                return "SELECT ? UNION ALL SELECT ?", (
                    self.root_value,
                    self.root_value,
                )
            return "SELECT ?", (self.root_value,)
        raise AssertionError("unexpected SQL during root setup")


def _harness() -> tuple[Engine, _TrackingSession, _Factory, _Recorder]:
    """构造内存 SQLite 与真实 Session 的 setup 测试夹具。

    Args:
        无。

    Returns:
        engine、追踪 Session、session factory 与 SQL recorder。

    Raises:
        SQLAlchemyError: 内存 engine 或事件监听器初始化失败时传播。
    """

    engine = create_engine("sqlite+pysqlite:///:memory:")
    session = _TrackingSession(engine)
    factory = _Factory(session)
    recorder = _Recorder()
    event.listen(engine, "before_cursor_execute", recorder.before_cursor_execute, retval=True)
    return engine, session, factory, recorder


def _store(factory: _Factory) -> _ExposedStore:
    """用 typed callable 构造仓储。

    Args:
        factory: 返回真实追踪会话的 callable。

    Returns:
        绑定该工厂的 JobStore。

    Raises:
        无。
    """

    return _ExposedStore(session_factory=factory)


def _close(engine: Engine, session: _TrackingSession) -> None:
    """结束测试用真实 Session 与 engine。

    Args:
        engine: 内存 SQLite engine。
        session: 追踪 Session。

    Returns:
        无。

    Raises:
        SQLAlchemyError: SQLAlchemy 资源关闭失败时传播。
    """

    session.close()
    engine.dispose()


def test_success_handoff_preserves_session_tenant_and_sql_order() -> None:
    """成功路径只执行 root 前缀并原样移交 Session 与 TenantId。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 身份、SQL 顺序或资源调用次数与合同不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    try:
        handed_session, tenant = _store(factory).open_session(_SCOPE)
        assert handed_session is session
        assert tenant is _TENANT
        assert factory.calls == session.begin_count == 1
        assert session.rollback_count == session.close_count == session.commit_count == 0
        assert len(recorder.statements) == 2
        assert "set_config" in recorder.statements[0]
        assert recorder.statements[1].startswith(_ROOT_SQL)
        assert "FOR KEY SHARE" in recorder.statements[1]
        assert recorder.binds == [(_TENANT.value,), (_TENANT.value,)]
        session.rollback()
    finally:
        _close(engine, session)


@pytest.mark.parametrize(
    "bad_value",
    [
        "00000000000000000000000000000001",
        "00000000-0000-0000-0000-000000000000",
        "00000000-0000-0000-0000-00000000000A",
    ],
)
def test_invalid_scope_fails_before_factory_and_sql(bad_value: str) -> None:
    """非法租户标识在 factory 和 SQL 前被拒绝。

    Args:
        bad_value: 非规范租户标识字符串。

    Returns:
        无。

    Raises:
        AssertionError: 非法 scope 未按输入错误拒绝时抛出。
    """

    engine, session, factory, recorder = _harness()
    scope = Principal(tenant_id=TenantId(bad_value), user_id="bad-scope").to_scope()
    try:
        with pytest.raises(JobInputError):
            _store(factory).open_session(scope)
        assert factory.calls == session.begin_count == 0
        assert session.rollback_count == session.close_count == 0
        assert recorder.statements == []
    finally:
        _close(engine, session)


@pytest.mark.parametrize("stage", ["guc", "root"])
def test_sql_setup_failure_rolls_back_and_closes_once(stage: str) -> None:
    """GUC 或 root SQL 失败均清理一次且不移交会话。

    Args:
        stage: 发生故障的 setup 阶段。

    Returns:
        无。

    Raises:
        AssertionError: 清理调用或安全错误合同不符时抛出。
    """

    marker = RuntimeError("private marker")
    engine, session, factory, recorder = _harness()
    if stage == "guc":
        recorder.guc_fault = marker
    else:
        recorder.root_fault = marker
    try:
        with pytest.raises(JobRepositoryFailureError) as caught:
            _store(factory).open_session(_SCOPE)
        assert caught.value.args == ()
        assert caught.value.__suppress_context__ is True
        assert str(marker) not in str(caught.value)
        assert session.rollback_count == session.close_count == 1
        assert session.commit_count == 0
        assert len(recorder.statements) == (1 if stage == "guc" else 2)
    finally:
        _close(engine, session)


def test_guc_acknowledgement_mismatch_stops_before_root() -> None:
    """租户 GUC 读回不符时不执行 root 查询。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: GUC 不符时仍执行 root 或未清理时抛出。
    """

    engine, session, factory, recorder = _harness()
    recorder.guc_value = "different-tenant"
    try:
        with pytest.raises(JobRepositoryFailureError):
            _store(factory).open_session(_SCOPE)
        assert len(recorder.statements) == 1
        assert session.rollback_count == session.close_count == 1
    finally:
        _close(engine, session)


def test_begin_failure_rolls_back_and_closes_once() -> None:
    """begin 失败仍分别尝试一次 rollback 与 close。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: begin 故障后的清理行为不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    session.begin_fault = RuntimeError("private begin marker")
    try:
        with pytest.raises(JobRepositoryFailureError) as caught:
            _store(factory).open_session(_SCOPE)
        assert caught.value.args == ()
        assert caught.value.__suppress_context__ is True
        assert factory.calls == 1
        assert session.begin_count == session.rollback_count == session.close_count == 1
        assert recorder.statements == []
    finally:
        session.begin_fault = None
        _close(engine, session)


@pytest.mark.parametrize(
    "root_value, multiple",
    [
        (None, False),
        ("wrong", False),
        ("00000000-0000-0000-0000-000000000002", False),
        (7, False),
        (_TENANT.value, True),
    ],
)
def test_invalid_or_missing_root_fails_closed(root_value: str | int | None, multiple: bool) -> None:
    """缺失或身份不符的根组织不能成功移交。

    Args:
        root_value: 模拟 root query 返回的标量。
        multiple: 是否模拟返回多行。

    Returns:
        无。

    Raises:
        AssertionError: root 校验未安全失败时抛出。
    """

    engine, session, factory, recorder = _harness()
    recorder.root_value = root_value
    recorder.root_multiple = multiple
    try:
        with pytest.raises(JobRepositoryFailureError):
            _store(factory).open_session(_SCOPE)
        assert session.rollback_count == session.close_count == 1
        assert session.commit_count == 0
        assert len(recorder.statements) == 2
    finally:
        _close(engine, session)


@pytest.mark.parametrize("rollback_fault", [RuntimeError("rollback marker"), KeyboardInterrupt(), SystemExit(7)])
@pytest.mark.parametrize("close_fault", [RuntimeError("close marker"), KeyboardInterrupt(), SystemExit(8)])
def test_primary_failure_preserves_first_cleanup_control_flow(
    rollback_fault: BaseException, close_fault: BaseException
) -> None:
    """普通 setup 错误时优先传播首个 cleanup 控制流异常。

    Args:
        rollback_fault: rollback 注入异常。
        close_fault: close 注入异常。

    Returns:
        无。

    Raises:
        AssertionError: cleanup 优先级或 exact-once 调用不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    recorder.root_fault = RuntimeError("primary marker")
    session.rollback_fault = rollback_fault
    session.close_fault = close_fault
    expected = (
        rollback_fault
        if not isinstance(rollback_fault, Exception)
        else close_fault if not isinstance(close_fault, Exception) else None
    )
    try:
        if expected is None:
            with pytest.raises(JobRepositoryFailureError) as caught:
                _store(factory).open_session(_SCOPE)
            assert caught.value.args == ()
            assert caught.value.__suppress_context__ is True
        else:
            with pytest.raises(type(expected)) as caught:
                _store(factory).open_session(_SCOPE)
            assert caught.value is expected
            assert caught.value.__suppress_context__ is True
        assert session.rollback_count == session.close_count == 1
        assert session.commit_count == 0
    finally:
        session.rollback_fault = None
        session.close_fault = None
        _close(engine, session)


@pytest.mark.parametrize("fault", [RuntimeError("factory marker"), KeyboardInterrupt(), SystemExit(9)])
def test_factory_failure_does_not_cleanup_unreturned_session(fault: BaseException) -> None:
    """factory 未返回 Session 时不执行会话 cleanup。

    Args:
        fault: factory 抛出的异常对象。

    Returns:
        无。

    Raises:
        AssertionError: factory 错误映射或 cleanup 计数不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    factory.fault = fault
    try:
        if isinstance(fault, Exception):
            with pytest.raises(JobRepositoryFailureError) as caught:
                _store(factory).open_session(_SCOPE)
            assert caught.value.args == ()
            assert caught.value.__suppress_context__ is True
        else:
            with pytest.raises(type(fault)) as caught:
                _store(factory).open_session(_SCOPE)
            assert caught.value is fault
        assert factory.calls == 1
        assert session.begin_count == session.rollback_count == session.close_count == 0
        assert recorder.statements == []
    finally:
        factory.fault = None
        _close(engine, session)


@pytest.mark.parametrize("primary_type", _CONTROL_FLOW)
def test_primary_control_flow_identity_wins(primary_type: type[BaseException]) -> None:
    """setup 控制流异常在普通清理错误前保持原对象。

    Args:
        primary_type: KeyboardInterrupt 或 SystemExit。

    Returns:
        无。

    Raises:
        AssertionError: primary identity 或清理次数不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    primary = primary_type("primary")
    recorder.root_fault = primary
    session.rollback_fault = RuntimeError("rollback marker")
    session.close_fault = RuntimeError("close marker")
    try:
        with pytest.raises(primary_type) as caught:
            _store(factory).open_session(_SCOPE)
        assert caught.value is primary
        assert session.rollback_count == session.close_count == 1
        assert session.commit_count == 0
    finally:
        session.rollback_fault = None
        session.close_fault = None
        _close(engine, session)


@pytest.mark.parametrize("root_value", ["not-a-string", "00000000-0000-0000-0000-000000000001"])
def test_root_success_requires_exact_canonical_identity(root_value: str) -> None:
    """root 标量只有精确规范身份才能通过 setup。

    Args:
        root_value: root query 的文本值。

    Returns:
        无。

    Raises:
        AssertionError: 身份检查行为与合同不符时抛出。
    """

    engine, session, factory, recorder = _harness()
    recorder.root_value = root_value
    try:
        if root_value == _TENANT.value:
            handed_session, tenant = _store(factory).open_session(_SCOPE)
            assert handed_session is session and tenant is _TENANT
            session.rollback()
        else:
            with pytest.raises(JobRepositoryFailureError):
                _store(factory).open_session(_SCOPE)
            assert session.rollback_count == session.close_count == 1
    finally:
        _close(engine, session)
