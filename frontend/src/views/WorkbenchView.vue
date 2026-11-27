<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            {{ row.status }}
            <span v-if="hasEvidenceConflict(row)" class="conflict-badge" data-testid="evidence-conflict">
              证据待确认
            </span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in actionsFor(row)"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.correctable && (row.status === '已归档' || row.status === '更正中')"
              class="link"
              type="button"
              data-testid="open-correct"
              @click="openCorrect(row)"
            >
              更正记录
            </button>
            <button
              v-if="meta.evidenceSource && hasObservationRef(row)"
              class="link"
              type="button"
              data-testid="open-evidence"
              @click="openEvidence(row)"
            >
              查看证据
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showCorrect" class="modal-backdrop" data-testid="correct-modal">
      <form class="modal" @submit.prevent="submitCorrect">
        <h3>更正观摩记录 #{{ correctTarget?.id }}</h3>
        <p class="modal-tip">
          更正不会退回原记录：提交后原内容会留存为证据版本，引用本次观摩的待签收反馈将转入证据待确认。
        </p>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="correctValues[field]" :data-testid="`correct-${field}`" />
        </label>
        <label class="create-field">
          <span>更正原因</span>
          <input v-model="correctReason" data-testid="correct-reason" placeholder="例如：O-8 教室编号登记错误" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCorrect = false">取消</button>
          <button class="btn primary" data-testid="submit-correct" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认更正' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showEvidence" class="modal-backdrop" data-testid="evidence-modal">
      <div class="modal">
        <h3>观摩证据 · 第{{ evidence?.version }}版<span v-if="evidence?.archived_snapshot">（签收时留痕）</span></h3>
        <p v-if="evidence?.reason" class="modal-tip">版本说明：{{ evidence.reason }}</p>
        <table class="data-table">
          <tbody>
            <tr v-for="(value, field) in evidence?.fields ?? {}" :key="field">
              <th>{{ field }}</th>
              <td>{{ value || '—' }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="showEvidence = false">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  correctEntry,
  createEntry,
  downloadEntries,
  fetchEvidence,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow, EvidencePayload } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const showCorrect = ref(false)
const correctTarget = ref<EntryRow | null>(null)
const correctValues = ref<Record<string, string>>({})
const correctReason = ref('')
const showEvidence = ref(false)
const evidence = ref<EvidencePayload | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function hasObservationRef(row: EntryRow): boolean {
  return String(row['反馈来源'] ?? '').startsWith('observation:')
}

function hasEvidenceConflict(row: EntryRow): boolean {
  return row['证据冲突'] === true
}

function actionsFor(row: EntryRow): string[] {
  const scoped = meta.statusActions?.[String(row.status)]
  const actions = scoped ?? meta.actions
  // 证据冲突的待办反馈：必须先确认改后的证据，才允许签收。
  if (hasEvidenceConflict(row) && !actions.includes('确认更正证据')) {
    return ['确认更正证据', ...actions]
  }
  return actions
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function openCorrect(row: EntryRow) {
  correctTarget.value = row
  correctValues.value = Object.fromEntries(
    meta.fields.map((field) => [field, String(row[field] ?? '')]),
  )
  correctReason.value = ''
  errorMessage.value = ''
  showCorrect.value = true
}

async function submitCorrect() {
  if (!correctTarget.value) return
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await correctEntry(
      meta.key,
      Number(correctTarget.value.id),
      correctValues.value,
      correctReason.value,
    )
    if (!result.ok) throw new Error(result.message)
    showCorrect.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '更正失败'
  } finally {
    creating.value = false
  }
}

async function openEvidence(row: EntryRow) {
  errorMessage.value = ''
  try {
    evidence.value = await fetchEvidence(meta.key, Number(row.id))
    showEvidence.value = true
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '证据读取失败'
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
