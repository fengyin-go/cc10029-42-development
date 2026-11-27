<template>
  <section class="page" data-module="teacher-public">
    <header class="page-head">
      <div>
        <h2>公示与反馈（教师视角）</h2>
        <p class="page-desc">
          被评教师在此只能查看匿名评语及核验结果；受理人、复核负责人与实名核验材料均不在此呈现。
        </p>
      </div>
    </header>

    <h3 class="section-title">已公示匿名评语</h3>
    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in publicColumns" :key="column">{{ column }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, index) in publicRows" :key="index">
          <td v-for="column in publicColumns" :key="column">{{ row[column] ?? '—' }}</td>
        </tr>
        <tr v-if="!publicRows.length">
          <td :colspan="publicColumns.length" class="empty-state">暂无已公示评议</td>
        </tr>
      </tbody>
    </table>

    <h3 class="section-title">反馈评语与核验结果</h3>
    <form class="filter-bar" @submit.prevent="loadFeedbackView">
      <label class="filter-item">
        <span>反馈单编号</span>
        <input v-model="feedbackId" data-testid="teacher-feedback-id" placeholder="输入反馈单 id" />
      </label>
      <button class="btn" type="submit">查看我的反馈</button>
    </form>
    <table v-if="feedbackView" class="data-table" data-testid="teacher-feedback-view">
      <thead>
        <tr>
          <th v-for="column in feedbackColumns" :key="column">{{ column }}</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td v-for="column in feedbackColumns" :key="column">{{ feedbackView[column] || '—' }}</td>
        </tr>
      </tbody>
    </table>

    <footer class="page-foot">
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchPublicReviews, fetchTeacherFeedbackView } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

// 与后端投影字段保持一致：只含评语与核验结果
const publicColumns = ['被评教师', '评议维度', '得分', '评议意见', '评议日期', '是否匿名']
const feedbackColumns = [
  '反馈要点', '改进建议', '反馈日期',
  '核验编号', '核验状态', '复核结论', '结论说明', '核验结论出处', '核验办结日期',
]

const publicRows = ref<EntryRow[]>([])
const feedbackView = ref<EntryRow | null>(null)
const feedbackId = ref('101')
const errorMessage = ref('')

async function loadPublic() {
  try {
    const payload = await fetchPublicReviews()
    publicRows.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '公示稿读取失败'
  }
}

async function loadFeedbackView() {
  errorMessage.value = ''
  try {
    feedbackView.value = await fetchTeacherFeedbackView(Number(feedbackId.value))
  } catch (error) {
    feedbackView.value = null
    errorMessage.value = error instanceof Error ? error.message : '反馈读取失败'
  }
}

onMounted(loadPublic)
</script>
