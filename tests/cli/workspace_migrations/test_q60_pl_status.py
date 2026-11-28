"""S3独立状态规则；集合追加不冒充RETURN终止或SQL行数更新。"""

import pytest

from utils.q60_pl_status import DiagnosticItem, SqlStatus, StatusEvent, get_diagnostics, transition


@pytest.mark.parametrize('event', (StatusEvent.SELECT_INTO, StatusEvent.PERFORM, StatusEvent.DML, StatusEvent.RETURN_QUERY))
@pytest.mark.parametrize('rows', (0, 1, 3, None))
def test_sql_state(event: StatusEvent, rows: int | None) -> None:
    """参数为SQL事件与处理行数；返回无；两个状态更新错误抛断言。"""
    state = transition(SqlStatus(True, 9), event, rows)
    assert state.row_count == rows
    assert state.found == (None if rows is None else rows > 0)
    assert get_diagnostics(state, DiagnosticItem.ROW_COUNT) == rows


@pytest.mark.parametrize('event', (StatusEvent.ASSIGNMENT, StatusEvent.DIAGNOSTICS, StatusEvent.RETURN_NEXT))
def test_preserve(event: StatusEvent) -> None:
    """参数为非SQL事件；返回无；重置FOUND或ROW_COUNT抛断言。"""
    old = SqlStatus(True, 8)
    assert transition(old, event) == old
    with pytest.raises(ValueError):
        transition(old, event, 2)
    with pytest.raises(ValueError):
        transition(old, event, iterated=True)


def test_loop_exit_and_invalid_inputs() -> None:
    """参数无；返回无；循环出口覆盖SQL行数、非法计数或STACKED漏拒抛断言。"""
    assert SqlStatus() == SqlStatus(False, 0)
    assert transition(SqlStatus(False, 8), StatusEvent.LOOP_EXIT, iterated=True) == SqlStatus(True, 8)
    assert transition(SqlStatus(True, 8), StatusEvent.LOOP_EXIT) == SqlStatus(None, 8)
    for rows in (-1, True):
        with pytest.raises(ValueError):
            SqlStatus(row_count=rows)
        with pytest.raises(ValueError):
            transition(SqlStatus(), StatusEvent.PERFORM, rows)
    with pytest.raises(ValueError):
        transition(SqlStatus(), StatusEvent.PERFORM, iterated=True)
    with pytest.raises(ValueError):
        get_diagnostics(SqlStatus(), DiagnosticItem.ROW_COUNT, stacked=True)
