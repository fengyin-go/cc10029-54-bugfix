"""跨模块查询和校验辅助函数。

为每个业务模块提供跨模块的数据完整性验证、状态联动、
幂等性和冲突检测能力。
"""
from __future__ import annotations

from typing import Any

from app.store import store


def find_by_module_and_id(module: str, entry_id: int) -> dict[str, Any] | None:
    """通用的跨模块实体查找。"""
    return store.find(module, entry_id)


def parse_module_ref(ref: Any) -> tuple[str, int] | None:
    """解析 'module:id' 形式的跨模块引用，无法解析时返回 None。"""
    text = str(ref or "").strip()
    if ":" not in text:
        return None
    module, _, raw = text.partition(":")
    try:
        return module, int(raw)
    except ValueError:
        return None


def require_entity(module: str, entry_id: int, context: str) -> dict[str, Any]:
    """查找并验证实体存在，否则抛出带模块上下文的异常。"""
    entry = store.find(module, entry_id)
    if entry is None:
        raise ValueError(f"跨模块校验失败：{context}引用的{module} #{entry_id} 不存在")
    return entry


def find_by_field(
    module: str, field: str, value: str | None
) -> list[dict[str, Any]]:
    """按字段值在指定模块中搜索所有匹配记录。"""
    if value is None:
        return []
    rows = store.rows(module)
    return [
        row for row in rows
        if str(row.get(field, "")).casefold() == value.casefold()
    ]


def check_entity_status(
    module: str, entry_id: int, allowed_statuses: list[str], context: str
) -> dict[str, Any]:
    """验证实体状态在允许范围内。"""
    entry = require_entity(module, entry_id, context)
    current = entry.get("status", "")
    if current not in allowed_statuses:
        raise ValueError(
            f"跨模块校验失败：{context}要求{module} #{entry_id} 状态为{'/'.join(allowed_statuses)}，"
            f"当前状态为'{current}'"
        )
    return entry


def has_any_entry_in_status(module: str, statuses: list[str]) -> bool:
    """检查模块中是否有任何记录处于指定状态。"""
    return any(
        row.get("status") in statuses
        for row in store.rows(module)
    )


def count_by_field_value(module: str, field: str, value: str) -> int:
    """统计模块中指定字段匹配的记录数。"""
    return sum(
        1 for row in store.rows(module)
        if str(row.get(field, "")).casefold() == value.casefold()
    )


def module_snapshot(module: str) -> dict[str, Any]:
    """获取模块的数据快照。"""
    rows = store.rows(module)
    return {
        "module": module,
        "count": len(rows),
        "pending": sum(1 for r in rows if r.get("pending")),
        "abnormal": sum(1 for r in rows if r.get("abnormal")),
    }


# ---------------------------------------------------------------------------
# 观摩证据（evidence）：归档观摩的更正、版本留痕与反馈待办联动
# ---------------------------------------------------------------------------

EVIDENCE_VERSIONS_KEY = "证据版本"
EVIDENCE_VERSION_KEY = "取证版本"
EVIDENCE_SIGNED_KEY = "签收取证版本"
EVIDENCE_CONFLICT_KEY = "证据冲突"
CORRECTION_COUNT_KEY = "更正次数"
CORRECTION_REASON_KEY = "更正原因"
EVIDENCE_HINT_KEY = "证据提示"

OBSERVATION_FIELDS = [
    "教师姓名", "课程名称", "授课日期", "观摩节次", "教室编号",
    "观摩人员", "评分等级", "亮点摘要",
]


def current_evidence_version(observation: dict[str, Any]) -> int:
    """观摩记录当前生效的证据版本号：未发生过更正即为第1版。"""
    versions = observation.get(EVIDENCE_VERSIONS_KEY)
    if isinstance(versions, list) and versions:
        return int(versions[-1].get("version", 1))
    return 1


def _snapshot_observation(observation: dict[str, Any], version: int, reason: str) -> dict[str, Any]:
    """把观摩记录当前字段固化成一份不可变证据快照。"""
    return {
        "version": version,
        "reason": reason,
        "fields": {
            field: observation.get(field, "")
            for field in OBSERVATION_FIELDS
        },
    }


def apply_observation_correction(
    observation: dict[str, Any], values: dict[str, Any], reason: str
) -> dict[str, Any]:
    """对已归档观摩执行更正。

    更正前先把原内容整份留痕为证据版本，再覆盖字段；状态保持「已归档」，
    不会退回原记录。随后把引用本次观摩的待签收反馈标记为证据冲突，
    已签收/已办结反馈保持其签收时钉住的证据版本不动。
    """
    versions = observation.setdefault(EVIDENCE_VERSIONS_KEY, [])
    # 首次更正时补存初始版本，保证每个版本都能回溯。
    if not versions:
        versions.append(_snapshot_observation(observation, 1, "初始归档依据"))
    next_version = current_evidence_version(observation) + 1

    # 先覆盖字段，再把更正后的内容固化为新版本快照。
    for field in OBSERVATION_FIELDS:
        if field in values:
            observation[field] = values[field]
    versions.append(_snapshot_observation(observation, next_version, reason))

    observation[CORRECTION_COUNT_KEY] = int(observation.get(CORRECTION_COUNT_KEY, 0)) + 1
    observation[CORRECTION_REASON_KEY] = reason
    # 归档事实不变；最终状态（已归档/更正中）由待办联动按冲突情况统一计算。
    sync_feedback_evidence_todo(observation["id"])
    return observation


def sync_feedback_evidence_todo(observation_id: int) -> None:
    """把观摩更正同步到反馈待办，并维护观摩的「更正中」状态。

    只有引用该观摩且尚未签收（草稿/待签收）的反馈会被标记证据冲突；
    已签收、已办结的反馈依据其签收时钉住的版本继续办理，不受影响。
    """
    pending_conflicts = 0
    for row in store.rows("feedback"):
        ref = parse_module_ref(row.get("反馈来源"))
        if ref is None or ref[0] != "observation" or ref[1] != observation_id:
            continue
        if row.get("status") in ("已签收", "已办结"):
            row[EVIDENCE_CONFLICT_KEY] = False
            continue
        pinned = row.get(EVIDENCE_VERSION_KEY)
        if pinned is None:
            # 历史数据未钉版本：以其登记时的初始版本视为第1版。
            pinned = 1
            row[EVIDENCE_VERSION_KEY] = 1
        observation = store.find("observation", observation_id)
        latest = current_evidence_version(observation) if observation else 1
        conflict = int(pinned) < latest
        row[EVIDENCE_CONFLICT_KEY] = conflict
        if conflict:
            pending_conflicts += 1
            row[EVIDENCE_HINT_KEY] = (
                f"来源观摩已更正至第{latest}版证据，当前反馈钉住第{pinned}版；"
                "请先确认更正后的证据才可签收"
            )
        else:
            row[EVIDENCE_HINT_KEY] = ""

    observation = store.find("observation", observation_id)
    if observation is not None:
        if pending_conflicts:
            observation["status"] = "更正中"
            observation["pending"] = True
        else:
            observation["status"] = "已归档"
            observation["pending"] = False


def get_observation_evidence(
    observation_id: int, version: int | None = None
) -> dict[str, Any] | None:
    """读取观摩证据。

    指定版本时返回该版本的留痕快照；未指定时返回当前生效内容。
    若指定版本不存在（例如尚未发生过更正），返回 None 由调用方提示。
    """
    observation = store.find("observation", observation_id)
    if observation is None:
        return None
    versions = observation.get(EVIDENCE_VERSIONS_KEY) or []
    if version is None:
        return {
            "observation_id": observation_id,
            "version": current_evidence_version(observation),
            "reason": observation.get(CORRECTION_REASON_KEY, ""),
            "fields": {
                field: observation.get(field, "")
                for field in OBSERVATION_FIELDS
            },
            "archived_snapshot": False,
        }
    for snapshot in versions:
        if int(snapshot.get("version", 0)) == version:
            return {
                "observation_id": observation_id,
                "version": version,
                "reason": snapshot.get("reason", ""),
                "fields": dict(snapshot.get("fields", {})),
                "archived_snapshot": True,
            }
    return None