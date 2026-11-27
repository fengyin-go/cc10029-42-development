/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
  /** 通用登记表单可填字段；为空表示该模块只能从受控入口发起（如核验单）。 */
  createFields?: string[]
  /** 行内受控动作，走专用接口而不是通用 /actions。 */
  rowFlows?: RowFlow[]
}

export type RowFlow = {
  action: string
  /** 提交到哪个专用接口（相对 /api 的路径前缀，运行时拼接行 id）。 */
  endpoint: string
  /** 弹窗里需要采集的字段。 */
  formFields: string[]
  /** 成功后是否刷新当前列表。 */
  reloadAfter?: boolean
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
