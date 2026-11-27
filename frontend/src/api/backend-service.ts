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

/** 更正已归档记录：旧内容由后端留痕为证据版本，不退回原记录。 */
export async function correctEntry(
  key: string,
  id: number,
  values: Record<string, string>,
  reason: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/correct`, {
    method: 'POST',
    body: JSON.stringify({ values, remark: reason }),
  })
  return await response.json()
}

/** 查看取证依据：反馈单返回签收时钉住的观摩证据，可按版本取留痕快照。 */
export async function fetchEvidence(
  key: string,
  id: number,
  version?: number,
): Promise<import('@/data/types').EvidencePayload> {
  const query = version ? `?version=${version}` : ''
  const response = await request(`/api/${key}/${id}/evidence${query}`)
  if (!response.ok) throw new Error('观摩证据读取失败')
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
