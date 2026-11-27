"""观摩归档状态流转与更正/取证联动测试（O-8：教室编号更正与反馈签收并发）。"""
from __future__ import annotations

from app.services.cross_module import (
    CORRECTION_COUNT_KEY,
    EVIDENCE_CONFLICT_KEY,
    EVIDENCE_HINT_KEY,
    EVIDENCE_SIGNED_KEY,
    EVIDENCE_VERSIONS_KEY,
    EVIDENCE_VERSION_KEY,
)
from app.services.feedback import FeedbackService
from app.services.observation import ObservationService
from app.store import store


def clear_all() -> None:
    for name in store.module_names():
        store.rows(name).clear()


def make_archived_observation(obs_svc: ObservationService, teacher: str = "王老师",
                              course: str = "高等数学", room: str = "A101"):
    obs, _ = obs_svc.create_entry({
        "教师姓名": teacher,
        "课程名称": course,
        "授课日期": "2026-10-08",
        "教室编号": room,
    })
    obs_svc.run_action(obs["id"], "提交记录")
    obs_svc.run_action(obs["id"], "归档记录")
    return obs


class TestArchivedStateFlow:
    """归档后的状态流转：普通重复提交不得重开归档。"""

    def setup_method(self):
        clear_all()
        self.obs_svc = ObservationService()

    def test_resubmit_archived_observation_is_rejected(self):
        obs = make_archived_observation(self.obs_svc)
        result, msg = self.obs_svc.run_action(obs["id"], "提交记录")
        assert result is None
        assert "已归档" in msg
        assert store.find("observation", obs["id"])["status"] == "已归档"

    def test_archived_observation_is_not_pending(self):
        obs = make_archived_observation(self.obs_svc)
        assert store.find("observation", obs["id"])["pending"] is False
        # 归档后再更正，无待办冲突时回到已归档，仍不计入待处理
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")
        row = store.find("observation", obs["id"])
        assert row["status"] == "已归档" and row["pending"] is False

    def test_repeat_archive_archived_observation_is_rejected(self):
        obs = make_archived_observation(self.obs_svc)
        result, _ = self.obs_svc.run_action(obs["id"], "归档记录")
        assert result is None
        assert store.find("observation", obs["id"])["status"] == "已归档"

    def test_archived_observation_cannot_return_to_draft_via_submit(self):
        obs = make_archived_observation(self.obs_svc)
        # 任何普通动作都不能把已归档记录退回原状态
        for action in ("提交记录", "退回修改", "归档记录"):
            result, _ = self.obs_svc.run_action(obs["id"], action)
            assert result is None
        assert store.find("observation", obs["id"])["status"] == "已归档"

    def test_correction_requires_archived_status(self):
        obs, _ = self.obs_svc.create_entry({
            "教师姓名": "王老师", "课程名称": "高等数学", "授课日期": "2026-10-08"
        })
        result, msg = self.obs_svc.correct_entry(obs["id"], {"教室编号": "B202"})
        assert result is None
        assert "只有已归档记录可以更正" in msg


class TestObservationCorrection:
    """观摩更正：留痕、不退回原记录、反馈待办同步。"""

    def setup_method(self):
        clear_all()
        self.obs_svc = ObservationService()
        self.fb_svc = FeedbackService()

    def test_correction_keeps_archived_and_stores_evidence_versions(self):
        obs = make_archived_observation(self.obs_svc, room="A101")
        updated, msg = self.obs_svc.correct_entry(
            obs["id"], {"教室编号": "A102"}, "O-8 教室编号登记错误"
        )
        assert updated is not None
        # 没有待签收反馈引用时，更正留痕后仍为已归档，不会重开归档
        assert updated["status"] == "已归档"
        assert updated["教室编号"] == "A102"
        assert updated[CORRECTION_COUNT_KEY] == 1
        versions = updated[EVIDENCE_VERSIONS_KEY]
        assert [v["version"] for v in versions] == [1, 2]
        assert versions[0]["fields"]["教室编号"] == "A101"  # 原证据完整留痕
        assert versions[1]["fields"]["教室编号"] == "A102"
        assert "原证据已留存为第1版" in msg

    def test_correction_without_actual_change_is_rejected(self):
        obs = make_archived_observation(self.obs_svc, room="A101")
        result, msg = self.obs_svc.correct_entry(obs["id"], {"教室编号": "A101"})
        assert result is None
        assert "未产生可登记的更正" in msg

    def test_correction_marks_unsigned_feedback_as_conflict(self):
        obs = make_archived_observation(self.obs_svc)
        fb, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师",
            "反馈要点": "课堂节奏偏快",
            "改进建议": "增加停顿与提问",
            "反馈来源": f"observation:{obs['id']}",
        })
        assert fb[EVIDENCE_VERSION_KEY] == 1
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")

        fb_row = store.find("feedback", fb["id"])
        assert fb_row[EVIDENCE_CONFLICT_KEY] is True
        assert "第2版" in fb_row[EVIDENCE_HINT_KEY]
        assert store.find("observation", obs["id"])["status"] == "更正中"

    def test_signed_feedback_is_not_touched_by_correction(self):
        obs = make_archived_observation(self.obs_svc)
        fb, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师",
            "反馈要点": "板书略小",
            "改进建议": "放大板书字号",
            "反馈来源": f"observation:{obs['id']}",
        })
        self.fb_svc.run_action(fb["id"], "签收反馈")
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")

        fb_row = store.find("feedback", fb["id"])
        assert fb_row["status"] == "已签收"
        assert fb_row[EVIDENCE_VERSION_KEY] == 1
        assert fb_row[EVIDENCE_SIGNED_KEY] == 1
        assert fb_row[EVIDENCE_CONFLICT_KEY] is False
        # 没有待办冲突，观摩更正后直接回到已归档
        assert store.find("observation", obs["id"])["status"] == "已归档"

    def test_feedback_of_another_lesson_stays_independent(self):
        """同一课程另一节课（另一条观摩）的反馈独立办理，不受本次更正影响。"""
        obs_o8 = make_archived_observation(self.obs_svc, room="A101")
        obs_other = make_archived_observation(self.obs_svc, room="C305")
        fb_o8, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师", "反馈要点": "O-8 问题", "改进建议": "x",
            "反馈来源": f"observation:{obs_o8['id']}",
        })
        fb_other, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师", "反馈要点": "另一节课问题", "改进建议": "y",
            "反馈来源": f"observation:{obs_other['id']}",
        })
        self.obs_svc.correct_entry(obs_o8["id"], {"教室编号": "A102"}, "O-8 更正")

        other_row = store.find("feedback", fb_other["id"])
        assert other_row[EVIDENCE_CONFLICT_KEY] is False
        # 另一节课的反馈在原证据下可直接签收
        result, _ = self.fb_svc.run_action(fb_other["id"], "签收反馈")
        assert result is not None and result["status"] == "已签收"
        # O-8 自己的反馈仍然冲突
        assert store.find("feedback", fb_o8["id"])[EVIDENCE_CONFLICT_KEY] is True


class TestSignOffEvidenceEligibility:
    """签收请求与更正同时到来：校验本次取证资格，一个窗口只能有一套证据。"""

    def setup_method(self):
        clear_all()
        self.obs_svc = ObservationService()
        self.fb_svc = FeedbackService()

    def _prepare(self):
        obs = make_archived_observation(self.obs_svc, room="A101")
        fb, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师",
            "反馈要点": "后排看不清板书",
            "改进建议": "使用麦克风并放大板书",
            "反馈来源": f"observation:{obs['id']}",
        })
        return obs, fb

    def test_signoff_blocked_when_evidence_is_stale(self):
        obs, fb = self._prepare()
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")
        result, msg = self.fb_svc.run_action(fb["id"], "签收反馈")
        assert result is None
        assert "一套证据" in msg
        assert "确认更正证据" in msg
        # 被拦截后反馈停留在原状态（登记后初始为草稿），未被错误签收
        assert store.find("feedback", fb["id"])["status"] == "草稿"

    def test_teacher_can_sign_under_original_evidence_without_correction(self):
        # 未发生更正时，手上的反馈可在原证据下直接完成签收
        obs, fb = self._prepare()
        result, _ = self.fb_svc.run_action(fb["id"], "签收反馈")
        assert result is not None and result["status"] == "已签收"
        assert store.find("feedback", fb["id"])[EVIDENCE_SIGNED_KEY] == 1
        assert store.find("observation", obs["id"])["status"] == "已归档"

    def test_confirm_corrected_evidence_then_signoff_succeeds(self):
        obs, fb = self._prepare()
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")
        # 教师必须先确认改后的证据
        confirmed, msg = self.fb_svc.run_action(fb["id"], "确认更正证据")
        assert confirmed is not None
        assert "第2版" in msg
        assert store.find("feedback", fb["id"])[EVIDENCE_VERSION_KEY] == 2
        assert store.find("feedback", fb["id"])[EVIDENCE_CONFLICT_KEY] is False
        # 冲突解除，观摩从「更正中」回到已归档
        assert store.find("observation", obs["id"])["status"] == "已归档"
        # 再签收即可
        result, _ = self.fb_svc.run_action(fb["id"], "签收反馈")
        assert result is not None and result["status"] == "已签收"
        assert store.find("feedback", fb["id"])[EVIDENCE_SIGNED_KEY] == 2

    def test_confirm_evidence_is_idempotent_when_already_latest(self):
        obs, fb = self._prepare()
        result, msg = self.fb_svc.run_action(fb["id"], "确认更正证据")
        assert result is None
        assert "已是最新" in msg

    def test_signed_feedback_keeps_opening_original_evidence_after_later_correction(self):
        obs, fb = self._prepare()
        self.fb_svc.run_action(fb["id"], "签收反馈")
        self.fb_svc.run_action(fb["id"], "确认办结")
        # 办结之后观摩又发生更正
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 二次更正")
        evidence = self.fb_svc.evidence_for(fb["id"])
        assert evidence is not None
        assert evidence["version"] == 1
        assert evidence["archived_snapshot"] is True
        assert evidence["fields"]["教室编号"] == "A101"

    def test_observation_evidence_endpoint_returns_snapshot_and_current(self):
        obs = make_archived_observation(self.obs_svc, room="A101")
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")
        old = self.obs_svc.evidence(obs["id"], 1)
        assert old["version"] == 1 and old["fields"]["教室编号"] == "A101"
        current = self.obs_svc.evidence(obs["id"])
        assert current["version"] == 2 and current["fields"]["教室编号"] == "A102"
        missing = self.obs_svc.evidence(obs["id"], 9)
        assert missing is None

    def test_new_feedback_after_correction_pins_latest_version(self):
        obs = make_archived_observation(self.obs_svc)
        self.obs_svc.correct_entry(obs["id"], {"教室编号": "A102"}, "O-8 更正")
        fb, _ = self.fb_svc.create_entry({
            "反馈对象": "王老师", "反馈要点": "新增问题", "改进建议": "z",
            "反馈来源": f"observation:{obs['id']}",
        })
        assert fb[EVIDENCE_VERSION_KEY] == 2
        result, _ = self.fb_svc.run_action(fb["id"], "签收反馈")
        assert result is not None and result["status"] == "已签收"

    def test_feedback_without_observation_ref_signs_normally(self):
        fb, _ = self.fb_svc.create_entry({
            "反馈对象": "李老师", "反馈要点": "常规反馈", "改进建议": "常规建议",
            "反馈来源": "教研例会",
        })
        result, _ = self.fb_svc.run_action(fb["id"], "签收反馈")
        assert result is not None and result["status"] == "已签收"
        assert self.fb_svc.evidence_for(fb["id"]) is None
