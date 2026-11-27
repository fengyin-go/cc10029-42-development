import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ------------------------------------------------------------ 匿名意见核验

export type ReviewFlowResult = {
  ok: boolean
  message: string
  entry?: EntryRow
  detail?: string
}

async function postJson(path: string, body: Record<string, unknown>): Promise<ReviewFlowResult> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    return { ok: false, message: data.detail ?? '操作被拒绝', detail: data.detail }
  }
  return data as ReviewFlowResult
}

/** 从反馈单发起匿名意见核验，同时为受理人登记受控实名材料。 */
export function openReviewCheck(
  feedbackId: number,
  values: Record<string, string>,
): Promise<ReviewFlowResult> {
  const {
    受理人, 当前复核负责人, 被评教师, 异议评语摘要,
    匿名评议人标识, 评议人真实姓名, 身份证件号, 身份核验说明,
  } = values
  return postJson(`/api/review-check/from-feedback/${feedbackId}`, {
    受理人, 当前复核负责人, 被评教师, 异议评语摘要,
    身份材料: { 匿名评议人标识, 评议人真实姓名, 身份证件号, 身份核验说明 },
  })
}

/** 主任改派复核负责人；后端提升版本号，使在途旧页面无法再提交。 */
export function reassignReviewer(
  caseId: number,
  values: Record<string, string>,
): Promise<ReviewFlowResult> {
  return postJson(`/api/review-check/${caseId}/reassign`, {
    新任复核负责人: values.新任复核负责人,
    操作人: values.操作人,
    改派原因: values.改派原因,
  })
}

/** 复核负责人提交正式结论，携带页面版本用于改派冲突检测。 */
export function submitReviewConclusion(
  caseId: number,
  values: Record<string, string>,
): Promise<ReviewFlowResult> {
  return postJson(`/api/review-check/${caseId}/conclusion`, {
    复核负责人: values.复核负责人,
    复核结论: values.复核结论,
    结论说明: values.结论说明,
    页面版本: values.页面版本 ? Number(values.页面版本) : null,
  })
}

/** 受控实名材料：仅本单受理人可查。 */
export async function fetchIdentityMaterial(
  caseId: number,
  handler: string,
): Promise<Record<string, unknown>> {
  const response = await request(`/api/review-check/${caseId}/identity-material`, {
    method: 'POST',
    body: JSON.stringify({ 受理人: handler }),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail ?? '无权查阅受控实名材料')
  return data
}

/** 教师视角的反馈：仅评语与核验结果。 */
export async function fetchTeacherFeedbackView(feedbackId: number): Promise<EntryRow> {
  const response = await request(`/api/review-check/feedback/${feedbackId}/teacher-view`)
  if (!response.ok) throw new Error('教师反馈视图读取失败')
  return await response.json()
}

/** 公示稿：仅已公示评议的匿名评语。 */
export async function fetchPublicReviews(): Promise<{ items: EntryRow[] }> {
  const response = await request('/api/review-check/public-reviews')
  if (!response.ok) throw new Error('公示稿读取失败')
  return await response.json()
}
