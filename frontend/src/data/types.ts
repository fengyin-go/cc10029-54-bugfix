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
  /** 按状态限定可执行动作；未列出的状态回退到 actions 全量按钮。 */
  statusActions?: Record<string, string[]>
  /** 归档后支持「更正记录」留痕修改的模块。 */
  correctable?: boolean
  /** 行内可查看跨模块观摩证据的模块（教学反馈）。 */
  evidenceSource?: boolean
}

export type EvidencePayload = {
  observation_id: number
  feedback_id?: number
  version: number
  reason: string
  archived_snapshot: boolean
  fields: Record<string, string>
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
