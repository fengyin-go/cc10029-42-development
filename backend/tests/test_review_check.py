"""匿名意见核验流程测试。

覆盖：
- 从反馈单发起核验、结论回写、办结采用结论；
- R-16 改派与在途确认冲突（原负责人刷新即知不可再提交、接任人可办理）；
- 两窗口并发提交只生成一份正式结论；
- 受控实名材料仅受理人可查，不进公示、不随结论送教师；
- 教师/公示视图只含评语与核验结果；
- 已办结的历史反馈保留原结论与出处。
"""
from __future__ import annotations

import threading

import pytest

from app.services.feedback import FeedbackService
from app.services.peer_review import PeerReviewService
from app.services.review_check import (
    IDENTITY_SENSITIVE_FIELDS,
    ReviewCheckService,
)
from app.store import store


def clear_all() -> None:
    for name in store.module_names():
        store.rows(name).clear()
    store.rows("identity_material").clear()


def make_feedback_with_review(teacher: str = "钱老师") -> dict:
    """造一条已公示匿名评议 + 一份反馈单，作为核验来源。"""
    review_svc = PeerReviewService()
    review, _ = review_svc.create_entry({
        "被评教师": teacher,
        "评议维度": "课堂组织",
        "得分": "82",
        "评议意见": "师生互动设计不足，建议增加随堂提问。",
        "评议人员": "匿名同行A",
        "是否匿名": "是",
    })
    review_svc.run_action(review["id"], "汇总评议")
    review_svc.run_action(review["id"], "公示结果")

    fb_svc = FeedbackService()
    fb, _ = fb_svc.create_entry({
        "反馈对象": teacher,
        "反馈要点": "课堂组织维度反馈",
        "改进建议": "师生互动设计不足，建议增加随堂提问。",
        "反馈来源": f"peer_review:{review['id']}",
        "接收教师": teacher,
    })
    return fb


class TestOpenFromFeedback:
    def setup_method(self):
        clear_all()
        self.svc = ReviewCheckService()
        self.fb_svc = FeedbackService()

    def test_open_creates_case_and_writeback_todo(self):
        fb = make_feedback_with_review()
        case = self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏",
            "当前复核负责人": "复核教师郑海",
            "身份材料": {"评议人真实姓名": "陈某", "身份证件号": "3101**********0034"},
        })
        assert case["status"] == "待核验"
        assert case["复核版本"] == 1
        # 回写反馈待办
        fb_row = store.find("feedback", fb["id"])
        assert fb_row["核验编号"] == case["核验编号"]
        assert fb_row["核验状态"] == "待核验"
        # 同步登记受控实名材料
        materials = store.rows("identity_material")
        assert len(materials) == 1
        assert materials[0]["关联核验单"] == case["id"]

    def test_cannot_open_twice_while_active(self):
        fb = make_feedback_with_review()
        self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏", "当前复核负责人": "复核教师郑海",
        })
        with pytest.raises(ValueError, match="已有在途核验"):
            self.svc.open_from_feedback(fb["id"], {
                "受理人": "教务员赵敏", "当前复核负责人": "复核教师吴磊",
            })

    def test_handler_and_reviewer_must_differ(self):
        fb = make_feedback_with_review()
        with pytest.raises(ValueError, match="受理人与复核负责人不能是同一个人"):
            self.svc.open_from_feedback(fb["id"], {
                "受理人": "同一人", "当前复核负责人": "同一人",
            })

    def test_generic_create_is_blocked(self):
        with pytest.raises(ValueError, match="只能从教学反馈单发起"):
            self.svc.create_entry({"关联反馈": 1, "被评教师": "x",
                                   "受理人": "a", "当前复核负责人": "b"})

    def test_cannot_open_for_settled_feedback(self):
        fb = make_feedback_with_review()
        self.fb_svc.run_action(fb["id"], "签收反馈")
        # 未发起核验的反馈单可正常办结
        ok, _ = self.fb_svc.run_action(fb["id"], "确认办结")
        assert ok is not None
        with pytest.raises(ValueError, match="已办结"):
            self.svc.open_from_feedback(fb["id"], {
                "受理人": "教务员赵敏", "当前复核负责人": "复核教师郑海",
            })


class TestReassignConflict:
    """R-16：改派与在途确认冲突。"""

    def setup_method(self):
        clear_all()
        self.svc = ReviewCheckService()
        self.fb_svc = FeedbackService()
        fb = make_feedback_with_review()
        self.fb_id = fb["id"]
        self.case = self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏",
            "当前复核负责人": "复核教师郑海",
        })

    def test_original_reviewer_cannot_submit_after_reassign(self):
        # 原复核人打开页面（持有版本 1）
        stale_version = self.case["复核版本"]
        # 主任改派
        self.svc.reassign(self.case["id"], "复核教师吴磊", "主任钱某", "回避改派")

        # 原复核人刷新后拿到的单据：负责人已变更、版本递增
        refreshed = store.find("review_check", self.case["id"])
        assert refreshed["当前复核负责人"] == "复核教师吴磊"
        assert refreshed["原复核负责人"] == "复核教师郑海"
        assert refreshed["复核版本"] == stale_version + 1
        assert len(refreshed["改派记录"]) == 1

        # 原复核人用旧页面提交：先因身份不符被拒
        result, msg = self.svc.submit_conclusion(
            self.case["id"], "复核教师郑海", "评语属实", "", stale_version
        )
        assert result is None
        assert "无权再提交" in msg

        # 即便伪造身份，过期版本号也会拦截
        result2, msg2 = self.svc.submit_conclusion(
            self.case["id"], "复核教师吴磊", "评语属实", "", stale_version
        )
        assert result2 is None
        assert "已发生改派" in msg2

    def test_new_reviewer_can_complete_and_write_back(self):
        self.svc.reassign(self.case["id"], "复核教师吴磊", "主任钱某", "回避改派")
        refreshed = store.find("review_check", self.case["id"])
        case, msg = self.svc.submit_conclusion(
            self.case["id"], "复核教师吴磊", "部分采纳", "互动建议成立，予以采纳",
            refreshed["复核版本"],
        )
        assert case is not None and case["status"] == "已出具结论"
        assert case["结论出具人"] == "复核教师吴磊"
        fb_row = store.find("feedback", self.fb_id)
        assert fb_row["核验状态"] == "已出具结论"
        assert fb_row["复核结论"] == "部分采纳"
        assert f"review_check:{self.case['id']}#v2" in fb_row["核验结论出处"]

    def test_cannot_reassign_after_conclusion(self):
        case, _ = self.svc.submit_conclusion(
            self.case["id"], "复核教师郑海", "评语属实", "", 1
        )
        assert case is not None
        with pytest.raises(ValueError, match="不能再改派"):
            self.svc.reassign(self.case["id"], "复核教师吴磊", "主任钱某", "x")


class TestConcurrentConclusion:
    """两个窗口同时提交不能生成两份正式结论。"""

    def setup_method(self):
        clear_all()
        self.svc = ReviewCheckService()
        fb = make_feedback_with_review()
        self.case = self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏", "当前复核负责人": "复核教师郑海",
        })

    def test_parallel_submits_yield_single_conclusion(self):
        outcomes: list[tuple] = []
        barrier = threading.Barrier(2)

        def submit(version: int) -> None:
            barrier.wait()  # 尽量让两个线程同时进入临界区
            outcomes.append(self.svc.submit_conclusion(
                self.case["id"], "复核教师郑海", f"结论-v{version}", "", version
            ))

        t1 = threading.Thread(target=submit, args=(1,))
        t2 = threading.Thread(target=submit, args=(1,))
        t1.start(); t2.start(); t1.join(); t2.join()

        success = [item for item in outcomes if item[0] is not None]
        rejected = [item for item in outcomes if item[0] is None]
        assert len(success) == 1, "只能生成一份正式结论"
        assert len(rejected) == 1
        assert "已出具正式结论" in rejected[0][1]
        # 结论以先成功者为准，不会被第二次覆盖
        case = store.find("review_check", self.case["id"])
        stored = [case["复核结论"]]
        assert stored == [success[0][0]["复核结论"]]

    def test_duplicate_submit_is_idempotent_guard(self):
        self.svc.submit_conclusion(self.case["id"], "复核教师郑海", "结论A", "", 1)
        result, msg = self.svc.submit_conclusion(
            self.case["id"], "复核教师郑海", "结论B", "", 1
        )
        assert result is None
        assert "不可重复提交" in msg
        assert store.find("review_check", self.case["id"])["复核结论"] == "结论A"


class TestFeedbackSettleGate:
    def setup_method(self):
        clear_all()
        self.svc = ReviewCheckService()
        self.fb_svc = FeedbackService()

    def test_settle_blocked_until_conclusion_then_uses_it(self):
        fb = make_feedback_with_review()
        case = self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏", "当前复核负责人": "复核教师郑海",
        })
        self.fb_svc.run_action(fb["id"], "签收反馈")
        # 在途核验期间禁止办结
        blocked, msg = self.fb_svc.run_action(fb["id"], "确认办结")
        assert blocked is None and "仍在" in msg

        # 出具结论后办结放行，并把结论固化进归档记录
        self.svc.submit_conclusion(case["id"], "复核教师郑海", "维持原评语", "", 1)
        settled, _ = self.fb_svc.run_action(fb["id"], "确认办结")
        assert settled is not None and settled["status"] == "已办结"
        assert settled["办结采用结论"] == "维持原评语"
        assert "review_check:" in settled["办结结论出处"]

    def test_feedback_without_review_settles_normally(self):
        fb = make_feedback_with_review()
        self.fb_svc.run_action(fb["id"], "签收反馈")
        settled, _ = self.fb_svc.run_action(fb["id"], "确认办结")
        assert settled is not None and settled["status"] == "已办结"
        assert "办结采用结论" not in settled


class TestControlledIdentityMaterial:
    def setup_method(self):
        clear_all()
        self.svc = ReviewCheckService()
        fb = make_feedback_with_review()
        self.case = self.svc.open_from_feedback(fb["id"], {
            "受理人": "教务员赵敏",
            "当前复核负责人": "复核教师郑海",
            "身份材料": {
                "匿名评议人标识": "匿名同行A",
                "评议人真实姓名": "陈某",
                "身份证件号": "3101**********0034",
                "身份核验说明": "已比对匿名映射表",
            },
        })

    def test_only_handler_can_read_material(self):
        material = self.svc.get_identity_material(self.case["id"], "教务员赵敏")
        assert material["评议人真实姓名"] == "陈某"
        # 接任复核人也不能看
        with pytest.raises(PermissionError, match="仅限本单受理人"):
            self.svc.get_identity_material(self.case["id"], "复核教师吴磊")
        with pytest.raises(PermissionError):
            self.svc.get_identity_material(self.case["id"], "被评教师钱老师")

    def test_identity_never_leaks_to_teacher_or_public_views(self):
        self.svc.submit_conclusion(self.case["id"], "复核教师郑海", "维持原评语", "", 1)
        case = store.find("review_check", self.case["id"])
        teacher_case = self.svc.teacher_case_view(case)
        teacher_feedback = self.svc.teacher_feedback_view(
            store.find("feedback", case["关联反馈"])
        )
        public = self.svc.list_public_reviews()

        for blob in (teacher_case, teacher_feedback, *public):
            dumped = str(blob)
            for sensitive in IDENTITY_SENSITIVE_FIELDS:
                assert sensitive not in blob
            assert "陈某" not in dumped
            assert "3101**********0034" not in dumped

        # 教师视图不含受理人、复核负责人、改派记录
        for internal in ("受理人", "当前复核负责人", "原复核负责人", "改派记录", "结论出具人"):
            assert internal not in teacher_case
            assert internal not in teacher_feedback
        # 但教师能看到评语和核验结果
        assert teacher_case["复核结论"] == "维持原评语"
        assert "师生互动" in teacher_feedback["改进建议"]

    def test_public_review_hides_reviewer_identity(self):
        public = self.svc.list_public_reviews()
        assert public and all("评议人员" not in row for row in public)
        assert all("匿名同行A" not in str(row) for row in public)


class TestLegacyRecords:
    """已办结的其他反馈保留原结论及出处，便于按原记录复查。"""

    def test_legacy_settled_feedback_keeps_original_source(self):
        clear_all()
        legacy = {
            "id": 900, "status": "已办结", "pending": False, "abnormal": False,
            "反馈对象": "周老师", "反馈要点": "板书规范", "改进建议": "统一标题层级",
            "反馈来源": "教学督导现场记录", "接收教师": "周老师",
            "核验编号": "", "核验状态": "已办结（沿用原记录）",
            "复核结论": "原反馈有效（核验流程上线前办结）",
            "核验结论出处": "legacy:feedback:900",
            "办结采用结论": "原反馈有效（核验流程上线前办结）",
            "办结结论出处": "legacy:feedback:900",
        }
        store.rows("feedback").append(legacy)
        row = store.find("feedback", 900)
        assert row["办结结论出处"] == "legacy:feedback:900"
        # 历史单没有对应核验单，办结闸门不干预
        assert FeedbackService()._check_review_gate(900) == ""
