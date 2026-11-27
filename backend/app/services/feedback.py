"""教学反馈领域服务：反馈单登记、签收、办结，含跨模块校验与观摩取证资格校验。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.cross_module import (
    EVIDENCE_CONFLICT_KEY,
    EVIDENCE_HINT_KEY,
    EVIDENCE_SIGNED_KEY,
    EVIDENCE_VERSION_KEY,
    current_evidence_version,
    get_observation_evidence,
    parse_module_ref,
    require_entity,
    sync_feedback_evidence_todo,
)
from app.store import store


class FeedbackService(BaseModuleService):
    MODULE = "feedback"
    ENTITY = "反馈单"
    OPERATION_TERM = "签收反馈"
    LIST_FIELDS = ["反馈对象", "反馈要点", "改进建议", "反馈来源", "接收教师", "反馈日期", "处理期限", "备注说明"]
    REQUIRED_FIELDS = ["反馈对象", "反馈要点", "改进建议"]
    STATUS_ORDER = ["草稿", "待签收", "已签收", "已办结"]
    ACTION_RULES = {"签收反馈": "已签收", "退回重提": "草稿", "确认办结": "已办结"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """创建反馈单，并校验跨模块引用：若反馈来源包含观摩ID，验证观摩记录存在并钉住取证版本。"""
        feedback_source = str(values.get("反馈来源", "") or "")
        ref = parse_module_ref(feedback_source)
        evidence_meta: dict[str, Any] = {}
        if ref is not None and ref[0] == "observation":
            obs_id = ref[1]
            observation = require_entity("observation", obs_id, "反馈单的观摩来源")
            # 登记即钉住本次取证使用的证据版本，后续观摩更正不会静默替换。
            evidence_meta = {
                EVIDENCE_VERSION_KEY: current_evidence_version(observation),
                EVIDENCE_CONFLICT_KEY: False,
                EVIDENCE_HINT_KEY: "",
            }

        entry, missing = super().create_entry(values)
        if entry is not None and evidence_meta:
            entry.update(evidence_meta)
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """执行动作，含幂等和跨模块校验。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 确认更正证据：处理观摩更正与签收并发的冲突，不属于普通状态流转动作。
        if action == "确认更正证据":
            return self.confirm_corrected_evidence(entry_id)

        # 签收反馈的幂等保护：已签收的不再重复签收
        if action == "签收反馈":
            if entry.get("status") == "已签收":
                return None, f"{self.ENTITY} {entry_id} 已是已签收状态，无需重复签收"
            if entry.get("status") == "已办结":
                return None, f"{self.ENTITY} {entry_id} 已办结，不可再签收"
            eligible, message = self._check_evidence_eligibility(entry)
            if not eligible:
                return None, message

        # 退回重提：已签收后不能退回
        if action == "退回重提":
            if entry.get("status") in ("已签收", "已办结"):
                return None, f"{self.ENTITY} {entry_id} 已经{entry.get('status')}，不可退回重提"

        # 确认办结：必须先签收
        if action == "确认办结":
            if entry.get("status") != "已签收":
                return None, f"{self.ENTITY} {entry_id} 必须先签收反馈，才能确认办结"

        result_entry, message = super().run_action(entry_id, action)

        # 签收成功：钉住签收取证版本并清除冲突标记，再联动观摩的「更正中」状态。
        if result_entry is not None and action == "签收反馈":
            ref = parse_module_ref(entry.get("反馈来源"))
            if ref is not None and ref[0] == "observation":
                entry[EVIDENCE_SIGNED_KEY] = entry.get(EVIDENCE_VERSION_KEY, 1)
                entry[EVIDENCE_CONFLICT_KEY] = False
                entry[EVIDENCE_HINT_KEY] = f"签收时使用第{entry[EVIDENCE_SIGNED_KEY]}版观摩证据"
                sync_feedback_evidence_todo(ref[1])

        return result_entry, message

    def _check_evidence_eligibility(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """校验本次签收的取证资格：一个反馈窗口只能使用一套证据。"""
        ref = parse_module_ref(entry.get("反馈来源"))
        if ref is None or ref[0] != "observation":
            return True, ""
        obs_id = ref[1]
        observation = store.find("observation", obs_id)
        if observation is None:
            return False, f"跨模块校验失败：反馈单引用的观摩记录 #{obs_id} 不存在，无法核验取证资格"

        pinned = entry.get(EVIDENCE_VERSION_KEY)
        if pinned is None:
            # 历史反馈未钉版本：按登记时的初始版本（第1版）补钉，保证可判定。
            pinned = 1
            entry[EVIDENCE_VERSION_KEY] = 1
        pinned = int(pinned)
        latest = current_evidence_version(observation)
        if pinned < latest:
            return False, (
                f"反馈单 {entry.get('id')} 钉住的是第{pinned}版观摩证据，来源观摩已更正至第{latest}版；"
                "本次签收只能使用一套证据，请先执行「确认更正证据」再签收"
            )
        return True, ""

    def confirm_corrected_evidence(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """教师确认改用更正后的证据：更新取证版本后即可在新证据下签收。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        ref = parse_module_ref(entry.get("反馈来源"))
        if ref is None or ref[0] != "observation":
            return None, f"{self.ENTITY} {entry_id} 未引用观摩记录，无需确认更正证据"
        if entry.get("status") in ("已签收", "已办结"):
            return None, f"{self.ENTITY} {entry_id} 已经{entry.get('status')}，证据已随签收固定，无需再确认"

        observation = store.find("observation", ref[1])
        if observation is None:
            return None, f"跨模块校验失败：反馈单引用的观摩记录 #{ref[1]} 不存在"

        latest = current_evidence_version(observation)
        old = int(entry.get(EVIDENCE_VERSION_KEY) or 1)
        if old >= latest:
            return None, f"{self.ENTITY} {entry_id} 的取证版本已是最新（第{latest}版），无需确认更正证据"

        entry[EVIDENCE_VERSION_KEY] = latest
        entry[EVIDENCE_CONFLICT_KEY] = False
        entry[EVIDENCE_HINT_KEY] = f"已确认改用第{latest}版观摩证据，可在当前证据下签收"
        sync_feedback_evidence_todo(ref[1])
        return entry, f"反馈单 {entry_id} 已确认改用第{latest}版观摩证据（原第{old}版），现在可以签收"

    def evidence_for(self, entry_id: int) -> dict[str, Any] | None:
        """返回反馈单对应的观摩证据；已签收/已办结反馈始终打开其签收时的版本。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        ref = parse_module_ref(entry.get("反馈来源"))
        if ref is None or ref[0] != "observation":
            return None
        signed_version = entry.get(EVIDENCE_SIGNED_KEY)
        if signed_version is not None:
            evidence = get_observation_evidence(ref[1], int(signed_version))
            if evidence is not None:
                evidence["feedback_id"] = entry_id
                return evidence
        evidence = get_observation_evidence(ref[1])
        if evidence is not None:
            evidence["feedback_id"] = entry_id
        return evidence
