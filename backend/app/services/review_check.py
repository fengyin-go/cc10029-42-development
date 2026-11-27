"""匿名意见核验领域服务。

流程：教师对反馈单中的匿名评语提出异议 -> 从反馈单发起核验单 -> 受理人登记受控实名材料 ->
复核负责人出具正式结论 -> 结论回写反馈待办 -> 反馈办结时必须采用该结论。

受控边界：
- 实名核验材料（identity_material）独立建表，只对本单受理人开放，不进入公示稿、不随结论送教师。
- 教师/公示视图只能看到评语与核验结果，看不到复核负责人、受理人等内部字段，更看不到身份材料。
- 改派通过版本号控制在途确认，配合进程锁保证两个窗口同时提交只会生成一份正式结论。
"""
from __future__ import annotations

import threading
from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

REVIEW_CHECK_MODULE = "review_check"
IDENTITY_MODULE = "identity_material"

# 进行中的核验状态：同一反馈单只允许有一笔在途核验
ACTIVE_STATUSES = ("待核验", "核验中")
CONCLUDED_STATUS = "已出具结论"

# 教师/公示视图可见的核验字段：只含结论，不含任何受理人、复核人信息
TEACHER_CASE_FIELDS = ("核验编号", "核验状态", "复核结论", "结论说明", "办结日期")
# 教师视图可见的反馈字段：评语 + 核验结果
TEACHER_FEEDBACK_FIELDS = (
    "反馈要点", "改进建议", "反馈日期",
    "核验编号", "核验状态", "复核结论", "结论说明", "核验结论出处", "核验办结日期",
)
# 公示视图可见的评议字段：评语内容，不含评议人员等内部信息
PUBLIC_REVIEW_FIELDS = (
    "被评教师", "评议维度", "得分", "评议意见", "评议日期", "是否匿名",
)
# 实名材料的敏感字段，任何对外投影都不得带出
IDENTITY_SENSITIVE_FIELDS = (
    "匿名评议人标识", "评议人真实姓名", "身份证件号", "身份核验说明",
)


class ReviewCheckService(BaseModuleService):
    MODULE = REVIEW_CHECK_MODULE
    ENTITY = "核验单"
    OPERATION_TERM = "出具结论"
    LIST_FIELDS = [
        "核验编号", "关联反馈", "关联评议", "被评教师", "异议评语摘要",
        "受理人", "当前复核负责人", "原复核负责人", "核验状态",
        "复核结论", "结论说明", "结论出具人", "办结日期", "复核版本", "改派记录",
    ]
    REQUIRED_FIELDS = ["关联反馈", "被评教师", "受理人", "当前复核负责人"]
    STATUS_ORDER = ["待核验", "核验中", "已出具结论", "已终止"]
    ACTION_RULES = {"受理核验": "核验中", "终止核验": "已终止"}
    NEGATIVE_ACTIONS = ["终止核验"]

    # 进程锁：内存仓库下保证改派与提交、并发提交之间的原子性
    _lock = threading.RLock()

    # ------------------------------------------------------------------ 创建

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """核验单不允许通用登记，必须从反馈单发起，以保证异议来源和回写链路受控。"""
        raise ValueError("核验单只能从教学反馈单发起，请在反馈单上使用「发起匿名意见核验」")

    def open_from_feedback(
        self, feedback_id: int, values: dict[str, Any]
    ) -> dict[str, Any]:
        """从反馈单发起匿名意见核验，同时为受理人登记一份受控实名材料。"""
        with self._lock:
            feedback = store.find("feedback", feedback_id)
            if feedback is None:
                raise ValueError(f"反馈单 {feedback_id} 不存在，无法发起核验")
            if feedback.get("status") == "已办结":
                raise ValueError(f"反馈单 {feedback_id} 已办结，不能再发起意见核验")

            # 同一反馈单只允许一笔在途核验，避免重复入口产生多份结论
            for case in store.rows(REVIEW_CHECK_MODULE):
                if case.get("关联反馈") == feedback_id and case.get("status") in ACTIVE_STATUSES:
                    raise ValueError(
                        f"反馈单 {feedback_id} 已有在途核验 {case.get('核验编号')}，不能重复发起"
                    )

            handler = str(values.get("受理人", "")).strip()
            reviewer = str(values.get("当前复核负责人", "")).strip()
            teacher = str(values.get("被评教师") or feedback.get("反馈对象", "")).strip()
            if not handler or not reviewer:
                raise ValueError("受理人和当前复核负责人为必填项")
            if handler == reviewer:
                raise ValueError("受理人与复核负责人不能是同一个人，确保受理与复核分离")

            # 解析反馈单关联的匿名评议，作为异议评语的出处
            review_id: int | None = None
            source = str(feedback.get("反馈来源", "") or "")
            if source.startswith("peer_review:"):
                try:
                    review_id = int(source.split(":", 1)[1])
                except ValueError:
                    review_id = None
            comment = str(
                values.get("异议评语摘要")
                or feedback.get("改进建议", "")
                or feedback.get("反馈要点", "")
            ).strip()

            case_rows = store.rows(REVIEW_CHECK_MODULE)
            new_id = max((int(row.get("id", 0)) for row in case_rows), default=0) + 1
            code = str(values.get("核验编号", "")).strip() or f"R-{new_id:02d}"
            case = {
                "id": new_id,
                "核验编号": code,
                "status": "待核验",
                "pending": True,
                "abnormal": False,
                "关联反馈": feedback_id,
                "关联评议": review_id,
                "被评教师": teacher,
                "异议评语摘要": comment,
                "受理人": handler,
                "当前复核负责人": reviewer,
                "原复核负责人": "",
                "复核版本": 1,
                "改派记录": [],
                "复核结论": "",
                "结论说明": "",
                "结论出具人": "",
                "办结日期": "",
            }
            case_rows.append(case)

            # 受控实名材料：独立建表，仅受理人可查，不与核验结论/公示稿混放
            identity = values.get("身份材料", {}) or {}
            material_rows = store.rows(IDENTITY_MODULE)
            material_rows.append({
                "id": max((int(row.get("id", 0)) for row in material_rows), default=0) + 1,
                "status": "受控",
                "pending": False,
                "abnormal": False,
                "关联核验单": new_id,
                "核验编号": code,
                "受理人": handler,
                "匿名评议人标识": str(identity.get("匿名评议人标识", "")).strip(),
                "评议人真实姓名": str(identity.get("评议人真实姓名", "")).strip(),
                "身份证件号": str(identity.get("身份证件号", "")).strip(),
                "身份核验说明": str(identity.get("身份核验说明", "")).strip(),
                "登记日期": date.today().isoformat(),
            })

            # 回写反馈待办：反馈单立即挂上核验编号与核验状态
            feedback["核验编号"] = code
            feedback["核验状态"] = "待核验"
            return case

    # ------------------------------------------------------------------ 改派

    def reassign(
        self, case_id: int, new_reviewer: str, operator: str, reason: str
    ) -> dict[str, Any]:
        """主任更换复核负责人：提升版本号并留痕，使在途页面的旧版本无法再提交。"""
        with self._lock:
            case = store.find(REVIEW_CHECK_MODULE, case_id)
            if case is None:
                raise ValueError(f"核验单 {case_id} 不存在或已归档")
            if case.get("status") in (CONCLUDED_STATUS, "已终止"):
                raise ValueError(
                    f"核验单 {case.get('核验编号')} 已{case.get('status')}，不能再改派"
                )
            new_reviewer = (new_reviewer or "").strip()
            if not new_reviewer:
                raise ValueError("新任复核负责人不能为空")
            old_reviewer = str(case.get("当前复核负责人", ""))
            if new_reviewer == old_reviewer:
                raise ValueError(f"{new_reviewer} 已是当前复核负责人，无需改派")

            case["原复核负责人"] = old_reviewer
            case["当前复核负责人"] = new_reviewer
            case["复核版本"] = int(case.get("复核版本", 1)) + 1
            case.setdefault("改派记录", []).append({
                "原复核负责人": old_reviewer,
                "新任复核负责人": new_reviewer,
                "操作人": (operator or "").strip(),
                "改派原因": (reason or "").strip(),
                "改派后版本": case["复核版本"],
                "改派日期": date.today().isoformat(),
            })
            # 改派意味着核验已进入办理阶段
            if case.get("status") == "待核验":
                case["status"] = "核验中"
            return case

    # ------------------------------------------------------------------ 结论

    def submit_conclusion(
        self,
        case_id: int,
        reviewer: str,
        conclusion: str,
        explanation: str,
        expected_version: int | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """复核负责人提交正式结论。

        三重保护保证只会生成一份正式结论：
        1. 进程锁串行化并发提交；
        2. 已出具结论的核验单拒绝再次提交；
        3. 提交人必须是当前复核负责人，且页面版本号与当前版本一致（改派后旧页面即失效）。
        """
        with self._lock:
            case = store.find(REVIEW_CHECK_MODULE, case_id)
            if case is None:
                return None, f"核验单 {case_id} 不存在或已归档"
            if case.get("status") == CONCLUDED_STATUS:
                return None, (
                    f"核验单 {case.get('核验编号')} 已出具正式结论"
                    f"（出具人：{case.get('结论出具人')}），不可重复提交"
                )
            if case.get("status") == "已终止":
                return None, f"核验单 {case.get('核验编号')} 已终止，不能提交结论"

            current_reviewer = str(case.get("当前复核负责人", ""))
            if (reviewer or "").strip() != current_reviewer:
                return None, (
                    f"复核负责人已改派为{current_reviewer}，"
                    f"{reviewer or '当前操作人'}无权再提交，请刷新页面后由现任负责人办理"
                )
            if expected_version is not None and int(expected_version) != int(
                case.get("复核版本", 1)
            ):
                return None, (
                    f"核验单 {case.get('核验编号')} 已发生改派（当前版本 "
                    f"{case.get('复核版本')}），页面数据已过期，请刷新后再提交"
                )
            if not (conclusion or "").strip():
                return None, "复核结论不能为空"

            case["复核结论"] = conclusion.strip()
            case["结论说明"] = (explanation or "").strip()
            case["结论出具人"] = current_reviewer
            case["办结日期"] = date.today().isoformat()
            case["status"] = CONCLUDED_STATUS
            case["pending"] = False
            case["abnormal"] = False

            self._write_back_to_feedback(case)
            return case, f"核验单 {case.get('核验编号')} 已出具正式结论并回写反馈待办"

    def _write_back_to_feedback(self, case: dict[str, Any]) -> None:
        """把正式结论回写到反馈待办，并记录出处，便于日后按原记录复查。"""
        feedback = store.find("feedback", int(case.get("关联反馈", 0)))
        if feedback is None:
            return
        version = int(case.get("复核版本", 1))
        feedback["核验状态"] = CONCLUDED_STATUS
        feedback["复核结论"] = case.get("复核结论", "")
        feedback["结论说明"] = case.get("结论说明", "")
        feedback["核验办结日期"] = case.get("办结日期", "")
        feedback["核验结论出处"] = (
            f"review_check:{case.get('id')}#v{version}（核验编号 {case.get('核验编号')}）"
        )

    # ---------------------------------------------------------- 实名材料受控

    def get_identity_material(
        self, case_id: int, requester: str
    ) -> dict[str, Any]:
        """实名核验材料仅本单受理人可查；其他人（含接任复核人）一律拒绝。"""
        case = store.find(REVIEW_CHECK_MODULE, case_id)
        if case is None:
            raise ValueError(f"核验单 {case_id} 不存在或已归档")
        if (requester or "").strip() != str(case.get("受理人", "")):
            raise PermissionError(
                "实名核验材料仅限本单受理人查阅，受控材料不可共享"
            )
        for material in store.rows(IDENTITY_MODULE):
            if int(material.get("关联核验单", 0)) == case_id:
                return dict(material)
        raise ValueError(f"核验单 {case_id} 暂无登记的实名核验材料")

    # ------------------------------------------------------------- 动作流转

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "受理核验" and entry.get("status") not in ACTIVE_STATUSES:
                return None, f"核验单 {entry.get('核验编号')} 当前为{entry.get('status')}，不可受理"
            if action == "终止核验" and entry.get("status") not in ACTIVE_STATUSES:
                return None, f"核验单 {entry.get('核验编号')} 已{entry.get('status')}，不可终止"
            return super().run_action(entry_id, action)

    # ----------------------------------------------------- 教师/公示投影视图

    def teacher_case_view(self, case: dict[str, Any]) -> dict[str, Any]:
        """教师可见的核验结果：只有结论本身，不含受理人、复核人、改派记录。"""
        view = {field: case.get(field, "") for field in TEACHER_CASE_FIELDS}
        # 核验状态在内部以 status 存储，对外投影为中文字段
        view["核验状态"] = case.get("status", "")
        return view

    def teacher_feedback_view(self, feedback: dict[str, Any]) -> dict[str, Any]:
        """教师反馈视图：仅评语 + 核验结果，剔除反馈来源等内部字段。"""
        view = {field: feedback.get(field, "") for field in TEACHER_FEEDBACK_FIELDS}
        # 兜底：绝不允许身份材料字段从反馈链路泄出
        for sensitive in IDENTITY_SENSITIVE_FIELDS:
            view.pop(sensitive, None)
        return view

    def public_review_view(self, review: dict[str, Any]) -> dict[str, Any]:
        """公示视图：仅匿名评语内容，剔除评议人员等内部信息。"""
        return {field: review.get(field, "") for field in PUBLIC_REVIEW_FIELDS}

    def list_public_reviews(self) -> list[dict[str, Any]]:
        """仅返回已公示的评议，并逐行做投影。"""
        rows = store.rows("peer_review")
        return [
            self.public_review_view(row)
            for row in rows
            if row.get("status") == "已公示"
        ]
