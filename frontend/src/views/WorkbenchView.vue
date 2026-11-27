<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button
          v-if="createFields.length"
          class="btn primary"
          data-testid="open-create"
          type="button"
          @click="openCreate"
        >
          登记{{ meta.entity }}
        </button>
        <p v-else class="page-desc">该单据为受控流程，需从「教学反馈」单发起，不支持直接登记。</p>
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
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-for="flow in rowFlows"
              :key="flow.action"
              class="link primary-link"
              type="button"
              :data-testid="`flow-${row.id}-${flow.action}`"
              @click="openFlow(flow, row)"
            >
              {{ flow.action }}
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
        <label v-for="field in createFields" :key="field" class="create-field">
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

    <div v-if="activeFlow" class="modal-backdrop" data-testid="flow-modal">
      <form class="modal" @submit.prevent="submitFlow">
        <h3>{{ activeFlow.action }} · {{ activeFlowRow?.核验编号 ?? `#${activeFlowRow?.id}` }}</h3>
        <p v-if="flowHint" class="flow-hint">{{ flowHint }}</p>
        <label v-for="field in activeFlow.formFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="flowValues[field]"
            :data-testid="`flow-${field}`"
            :required="field !== '改派原因' && field !== '结论说明' && field !== '身份核验说明' && field !== '异议评语摘要' && field !== '被评教师'"
          />
        </label>
        <pre v-if="flowResult" class="flow-result" data-testid="flow-result">{{ flowResult }}</pre>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeFlow">取消</button>
          <button class="btn primary" data-testid="submit-flow" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认提交' }}
          </button>
        </div>
      </form>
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
  createEntry,
  downloadEntries,
  fetchIdentityMaterial,
  listEntries,
  moduleMeta,
  openReviewCheck,
  reassignReviewer,
  runAction as applyAction,
  submitReviewConclusion,
} from '@/api/backend-service'
import type { EntryRow, RowFlow } from '@/data/types'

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
// 受控模块（如核验单）没有通用登记入口；其余模块沿用全部业务字段
const createFields = computed(() => meta.createFields ?? meta.fields)
const rowFlows = computed<RowFlow[]>(() => meta.rowFlows ?? [])

// 受控行内流程（发起核验 / 改派 / 出具结论 / 查阅实名材料）
const activeFlow = ref<RowFlow | null>(null)
const activeFlowRow = ref<EntryRow | null>(null)
const flowValues = ref<Record<string, string>>({})
const flowResult = ref('')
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
  createValues.value = Object.fromEntries(createFields.value.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

const flowHint = computed(() => {
  if (!activeFlow.value) return ''
  if (activeFlow.value.action === '出具正式结论') {
    return '提交会校验复核负责人与页面版本；若期间发生改派，请关闭弹窗刷新列表后再办理。'
  }
  if (activeFlow.value.action === '查阅实名材料') {
    return '实名核验材料受控，仅本单受理人可查，不进入公示稿、不随结论送教师。'
  }
  if (activeFlow.value.action === '改派复核负责人') {
    return '改派后版本号递增，原复核负责人在途页面将无法再提交结论。'
  }
  return ''
})

function openFlow(flow: RowFlow, row: EntryRow) {
  activeFlow.value = flow
  activeFlowRow.value = row
  flowResult.value = ''
  errorMessage.value = ''
  const initial: Record<string, string> = Object.fromEntries(
    flow.formFields.map((field) => [field, '']),
  )
  // 出具结论时默认带入当前页面版本，用于后端改派冲突检测
  if (flow.action === '出具正式结论' && row.复核版本 !== undefined) {
    initial.页面版本 = String(row.复核版本)
  }
  flowValues.value = initial
}

function closeFlow() {
  activeFlow.value = null
  activeFlowRow.value = null
  flowValues.value = {}
  flowResult.value = ''
}

async function submitFlow() {
  if (!activeFlow.value || !activeFlowRow.value) return
  creating.value = true
  errorMessage.value = ''
  flowResult.value = ''
  const row = activeFlowRow.value
  const flow = activeFlow.value
  try {
    if (flow.action === '发起匿名意见核验') {
      const result = await openReviewCheck(Number(row.id), flowValues.value)
      if (!result.ok) throw new Error(result.message)
      flowResult.value = result.message
    } else if (flow.action === '改派复核负责人') {
      const result = await reassignReviewer(Number(row.id), flowValues.value)
      if (!result.ok) throw new Error(result.message)
      flowResult.value = result.message
    } else if (flow.action === '出具正式结论') {
      const result = await submitReviewConclusion(Number(row.id), flowValues.value)
      if (!result.ok) throw new Error(result.message)
      flowResult.value = result.message
    } else if (flow.action === '查阅实名材料') {
      const material = await fetchIdentityMaterial(Number(row.id), flowValues.value.受理人)
      flowResult.value = JSON.stringify(material, null, 2)
    }
    if (flow.reloadAfter) {
      closeFlow()
      await reload()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  } finally {
    creating.value = false
  }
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
