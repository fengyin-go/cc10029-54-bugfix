"""课堂观摩领域服务：观摩记录登记、提交、修改、归档、更正，含状态联动和跨模块校验。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.cross_module import (
    CORRECTION_COUNT_KEY,
    EVIDENCE_VERSIONS_KEY,
    apply_observation_correction,
    current_evidence_version,
    get_observation_evidence,
)

# 归档后允许执行的动作：只有「更正记录」，普通状态动作一律不得重开归档。
ARCHIVED_BLOCKED_ACTIONS = ("提交记录", "退回修改", "归档记录")


class ObservationService(BaseModuleService):
    MODULE = "observation"
    ENTITY = "观摩记录"
    OPERATION_TERM = "提交记录"
    LIST_FIELDS = ["教师姓名", "课程名称", "授课日期", "观摩节次", "教室编号", "观摩人员", "评分等级", "亮点摘要"]
    REQUIRED_FIELDS = ["教师姓名", "课程名称", "授课日期"]
    # 「更正中」是归档后的挂起态，必须排在终态「已归档」之前，
    # 保证基类按末位状态计算 pending 时归档记录仍为 False。
    STATUS_ORDER = ["草稿", "待提交", "已提交", "更正中", "已归档"]
    ACTION_RULES = {"提交记录": "已提交", "退回修改": "草稿", "归档记录": "已归档"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """执行动作，含状态联动约束。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 归档（含更正中）记录的状态流转总守卫：
        # 普通重复提交/退回/归档都不能重开归档，只有更正流程可以留痕修改。
        if entry.get("status") in ("已归档", "更正中") and action in ARCHIVED_BLOCKED_ACTIONS:
            if action == "退回修改":
                reason = "已归档，不可退回修改"
            else:
                reason = f"已归档，不可再执行「{action}」"
            return None, (
                f"{self.ENTITY} {entry_id} {reason}；"
                "如需修改请使用「更正记录」，更正不会退回原记录"
            )

        # 归档记录：必须是已提交的才能归档
        if action == "归档记录":
            if entry.get("status") not in ("已提交", "待提交"):
                return None, f"{self.ENTITY} {entry_id} 当前状态为'{entry.get('status')}'，必须先提交再归档"

        # 退回修改：已提交后不能退回
        if action == "退回修改":
            if entry.get("status") in ("已提交",):
                return None, f"{self.ENTITY} {entry_id} 已经{entry.get('status')}，不可退回修改"

        return super().run_action(entry_id, action)

    def correct_entry(
        self, entry_id: int, values: dict[str, Any], reason: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """对已归档观摩执行更正。

        更正不改变归档事实、不退回原记录：原内容整份固化为证据版本后再覆盖字段，
        引用本次观摩的待签收反馈会同步进入证据冲突待办。
        """
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") not in ("已归档", "更正中"):
            return None, (
                f"{self.ENTITY} {entry_id} 当前状态为'{entry.get('status')}'，"
                "只有已归档记录可以更正"
            )

        changes = {
            field: values[field]
            for field in self.LIST_FIELDS
            if field in values and str(values[field]).strip() != str(entry.get(field, ""))
        }
        if not changes:
            return None, "更正内容与原记录完全相同，未产生可登记的更正"

        reason = str(reason or "").strip() or "归档后字段更正"
        updated = apply_observation_correction(entry, changes, reason)
        return updated, (
            f"{self.ENTITY}已更正，原证据已留存为第{current_evidence_version(updated) - 1}版，"
            f"当前为第{current_evidence_version(updated)}版"
        )

    def evidence(
        self, entry_id: int, version: int | None = None
    ) -> dict[str, Any] | None:
        """读取观摩证据：默认当前版本，指定版本时返回留痕快照。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        if version is not None and not entry.get(EVIDENCE_VERSIONS_KEY):
            return None
        return get_observation_evidence(entry_id, version)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is not None:
            entry[CORRECTION_COUNT_KEY] = 0
        return entry, missing
