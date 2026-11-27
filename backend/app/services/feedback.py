"""教学反馈领域服务：反馈单登记、签收、办结，含跨模块校验与匿名意见核验联动。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.cross_module import check_entity_status, require_entity
from app.services.review_check import ACTIVE_STATUSES, CONCLUDED_STATUS, REVIEW_CHECK_MODULE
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
        """创建反馈单，并校验跨模块引用：若反馈来源包含观摩ID，验证观摩记录存在。"""
        # 如果反馈来源引用了具体的观摩记录ID，需要验证
        feedback_source = str(values.get("反馈来源", "") or "")
        if feedback_source.startswith("observation:"):
            obs_id_str = feedback_source.split(":", 1)[1]
            try:
                obs_id = int(obs_id_str)
                require_entity("observation", obs_id, "反馈单的观摩来源")
            except ValueError:
                pass  # 非数字ID不校验

        return super().create_entry(values)

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """执行动作，含幂等和跨模块校验。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 签收反馈的幂等保护：已签收的不再重复签收
        if action == "签收反馈":
            if entry.get("status") == "已签收":
                return None, f"{self.ENTITY} {entry_id} 已是已签收状态，无需重复签收"
            if entry.get("status") == "已办结":
                return None, f"{self.ENTITY} {entry_id} 已办结，不可再签收"

        # 退回重提：已签收后不能退回
        if action == "退回重提":
            if entry.get("status") in ("已签收", "已办结"):
                return None, f"{self.ENTITY} {entry_id} 已经{entry.get('status')}，不可退回重提"

        # 确认办结：必须先签收
        if action == "确认办结":
            if entry.get("status") != "已签收":
                return None, f"{self.ENTITY} {entry_id} 必须先签收反馈，才能确认办结"
            blocked = self._check_review_gate(entry_id)
            if blocked:
                return None, blocked

        result = super().run_action(entry_id, action)

        # 办结时采用核验结论：把已出具的结论固化进反馈归档记录，保留出处便于复查
        if result[0] is not None and action == "确认办结":
            case = self._find_review_case(entry_id)
            if case is not None:
                entry["办结采用结论"] = case.get("复核结论", "")
                entry["办结结论出处"] = entry.get("核验结论出处", "")
        return result

    @staticmethod
    def _find_review_case(feedback_id: int) -> dict[str, Any] | None:
        for case in store.rows(REVIEW_CHECK_MODULE):
            if int(case.get("关联反馈", 0)) == feedback_id:
                return case
        return None

    def _check_review_gate(self, feedback_id: int) -> str:
        """办结闸门：发起过核验的反馈单，必须等正式结论出具后才能办结。"""
        case = self._find_review_case(feedback_id)
        if case is None:
            return ""  # 未发起核验的反馈单沿用原办结流程
        status = str(case.get("status", ""))
        if status in ACTIVE_STATUSES:
            return (
                f"反馈单 {feedback_id} 的匿名意见核验（{case.get('核验编号')}）仍在{status}，"
                "须等待正式核验结论出具后方可办结"
            )
        if status != CONCLUDED_STATUS:
            return f"反馈单 {feedback_id} 的核验单状态为{status}，暂不能办结"
        return ""