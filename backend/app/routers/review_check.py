"""匿名意见核验专用路由。

与通用资源路由分离：发起核验、改派、出具结论、受控实名材料、教师/公示投影
都有独立的入参和权限边界，避免通用登记/导出接口绕过受控流程。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.review_check import ReviewCheckService
from app.store import store

router = APIRouter(prefix="/api/review-check", tags=["匿名意见核验"])

service = ReviewCheckService()


class IdentityMaterialPayload(BaseModel):
    匿名评议人标识: str = ""
    评议人真实姓名: str = ""
    身份证件号: str = ""
    身份核验说明: str = ""


class OpenCheckPayload(BaseModel):
    受理人: str
    当前复核负责人: str
    被评教师: str = ""
    异议评语摘要: str = ""
    身份材料: IdentityMaterialPayload = Field(default_factory=IdentityMaterialPayload)


class ReassignPayload(BaseModel):
    新任复核负责人: str
    操作人: str
    改派原因: str = ""


class ConclusionPayload(BaseModel):
    复核负责人: str
    复核结论: str
    结论说明: str = ""
    页面版本: int | None = None


class RequesterPayload(BaseModel):
    受理人: str


@router.post("/from-feedback/{feedback_id}", response_model=ActionResult)
def open_from_feedback(feedback_id: int, payload: OpenCheckPayload) -> ActionResult:
    """从反馈单发起匿名意见核验，并同步登记受理人的受控实名材料。"""
    if store.find("feedback", feedback_id) is None:
        raise HTTPException(status_code=404, detail=f"反馈单 {feedback_id} 不存在或已归档")
    try:
        case = service.open_from_feedback(feedback_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ActionResult(ok=True, message="核验单已发起，结论将回写反馈待办", entry=case)


@router.post("/{case_id}/reassign", response_model=ActionResult)
def reassign(case_id: int, payload: ReassignPayload) -> ActionResult:
    """主任改派复核负责人：版本号递增，在途旧页面将无法再提交结论。"""
    try:
        case = service.reassign(
            case_id, payload.新任复核负责人, payload.操作人, payload.改派原因
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ActionResult(ok=True, message="复核负责人已改派，原负责人在途页面已失效", entry=case)


@router.post("/{case_id}/conclusion", response_model=ActionResult)
def submit_conclusion(case_id: int, payload: ConclusionPayload) -> ActionResult:
    """复核负责人提交正式结论；并发/越权/过期版本都会被拦截，只生成一份结论。"""
    case, message = service.submit_conclusion(
        case_id,
        payload.复核负责人,
        payload.复核结论,
        payload.结论说明,
        payload.页面版本,
    )
    if case is None:
        raise HTTPException(status_code=409, detail=message)
    return ActionResult(ok=True, message=message, entry=case)


@router.post("/{case_id}/identity-material")
def get_identity_material(case_id: int, payload: RequesterPayload) -> dict[str, Any]:
    """受控实名材料：仅本单受理人可查，不随结论送教师、不进入公示稿。"""
    try:
        return service.get_identity_material(case_id, payload.受理人)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/cases/{case_id}/teacher-view")
def teacher_case_view(case_id: int) -> dict[str, Any]:
    """教师查看核验结果：只含结论，不含受理人/复核人/改派记录/身份材料。"""
    case = store.find("review_check", case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"核验单 {case_id} 不存在或已归档")
    return service.teacher_case_view(case)


@router.get("/feedback/{feedback_id}/teacher-view")
def teacher_feedback_view(feedback_id: int) -> dict[str, Any]:
    """教师反馈视图：仅匿名评语与核验结果。"""
    feedback = store.find("feedback", feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail=f"反馈单 {feedback_id} 不存在或已归档")
    return service.teacher_feedback_view(feedback)


@router.get("/public-reviews")
def public_reviews() -> dict[str, Any]:
    """公示稿：仅已公示评议的匿名评语，剔除评议人员等内部字段。"""
    return {"items": service.list_public_reviews()}
