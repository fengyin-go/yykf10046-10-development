<template>
  <section class="page" data-module="prediction-detail">
    <header class="page-head">
      <div>
        <h2>预测详情 · {{ predId }}</h2>
        <p class="page-desc">
          凭预测复核授权联核对原决定、当前经办责任与可办动作；下方纠错材料可追到实际接受的授权身份。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" :to="`/prediction?keyword=${encodeURIComponent(predId)}`">返回预测结果列表</RouterLink>
      </div>
    </header>

    <p v-if="state === 'error'" role="alert" class="error-text">
      预测详情读取失败：{{ errorMessage }} <button class="btn" @click="reload">重试</button>
    </p>
    <p v-else-if="state === 'loading'" role="status">正在读取授权联与纠错材料…</p>

    <template v-else>
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">原始负责人（原决定）</span>
          <strong class="stat-value">{{ auth.原决定.原始负责人 || '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">当前经办人（继任责任）</span>
          <strong class="stat-value">{{ auth.当前经办人 || '—' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">可办动作</span>
          <strong class="stat-value">{{ auth.可办动作.可办结 ? `可办结（${auth.可办动作.办结身份}）` : '仅查询' }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">有效授权联</span>
          <strong class="stat-value">{{ auth.有效授权联?.授权联编号 || '无' }}</strong>
        </article>
      </div>

      <div class="detail-grid">
        <article class="detail-card">
          <h3>原决定快照</h3>
          <dl class="kv-list">
            <template v-for="(value, key) in auth.原决定" :key="String(key)">
              <dt>{{ key }}</dt><dd>{{ value || '—' }}</dd>
            </template>
          </dl>
          <p class="hint">{{ auth.可办动作.说明 }}</p>
        </article>

        <article class="detail-card">
          <h3>预测复核授权联</h3>
          <dl v-if="auth.有效授权联" class="kv-list">
            <dt>授权联编号</dt><dd>{{ auth.有效授权联.授权联编号 }}</dd>
            <dt>来源交接单</dt><dd>{{ auth.有效授权联.交接单编号 }}</dd>
            <dt>原经办人 → 继任经办人</dt>
            <dd>{{ auth.有效授权联.原经办人 }} → {{ auth.有效授权联.继任经办人 }}</dd>
            <dt>授权范围</dt><dd>{{ auth.有效授权联.授权范围 }}</dd>
            <dt>交接时原决定</dt><dd>{{ auth.有效授权联.交接时原决定 }}</dd>
            <dt>签发日期</dt><dd>{{ auth.有效授权联.签发日期 }}</dd>
          </dl>
          <p v-else class="hint">暂无有效授权联，办理权属于预测记录上的负责人。</p>
          <details>
            <summary>历史授权联（{{ auth.历史授权联.length }}）</summary>
            <ul class="grant-history">
              <li v-for="grant in auth.历史授权联" :key="grant.授权联编号">
                {{ grant.授权联编号 }} · {{ grant.status }} ·
                {{ grant.原经办人 }} → {{ grant.继任经办人 }} · {{ grant.签发日期 }}
              </li>
            </ul>
          </details>
        </article>
      </div>

      <article class="detail-card">
        <h3>纠错材料与授权身份追溯</h3>
        <div class="table-scroll"><table class="data-table">
          <thead>
            <tr><th>材料类型</th><th>材料状态</th><th>登记编号</th><th>实际授权身份</th><th>授权联编号</th><th>继任经办人</th></tr>
          </thead>
          <tbody>
            <template v-for="group in materialRows" :key="group.type">
              <tr v-for="item in group.items" :key="`${group.type}-${item.材料.id}`">
                <td>{{ group.type }}</td>
                <td>{{ item.材料.status }}</td>
                <td>{{ item.材料.登记编号 ?? item.材料.离线编号 ?? '—' }}</td>
                <td>{{ item.实际授权身份 || '—' }}</td>
                <td>{{ item.授权联编号 || '—' }}</td>
                <td>{{ item.授权联?.继任经办人 || '—' }}</td>
              </tr>
            </template>
            <tr v-if="!hasMaterials">
              <td colspan="6" class="empty-state">该预测暂无纠错材料</td>
            </tr>
          </tbody>
        </table></div>
      </article>

      <article class="detail-card">
        <h3>从预测详情发起人工复核</h3>
        <form class="review-form" @submit.prevent="submitReview">
          <label>
            <span>复核人员</span>
            <input v-model="reviewForm.复核人员" data-testid="review-person" required />
          </label>
          <label>
            <span>复核意见</span>
            <input v-model="reviewForm.复核意见" data-testid="review-opinion" required />
          </label>
          <label>
            <span>最终类别</span>
            <input v-model="reviewForm.最终类别" data-testid="review-category" />
          </label>
          <button class="btn primary" data-testid="submit-review" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '发起复核' }}
          </button>
        </form>
        <p v-if="actionMessage" class="hint" :class="{ 'error-text': !lastOk }">{{ actionMessage }}</p>
      </article>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createReviewFromPrediction,
  loadCorrectionMaterials,
  loadPredictionAuthorization,
} from '@/api/backend-service'

const props = defineProps<{ predId: string }>()
const predId = decodeURIComponent(props.predId)

type AnyRecord = Record<string, any>
const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const auth = ref<AnyRecord>({ 原决定: {}, 可办动作: {}, 历史授权联: [] })
const materials = ref<AnyRecord>({ 复核材料: [], 纠错材料: [], 离线动作: [] })
const submitting = ref(false)
const actionMessage = ref('')
const lastOk = ref(true)
const reviewForm = reactive({ 复核人员: '', 复核意见: '', 最终类别: '' })

const materialRows = computed(() => [
  { type: '人工复核', items: materials.value.复核材料 ?? [] },
  { type: '纠错反馈', items: materials.value.纠错材料 ?? [] },
  { type: '离线动作', items: materials.value.离线动作 ?? [] },
])
const hasMaterials = computed(() => materialRows.value.some((group) => group.items.length > 0))

async function reload() {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    const [authView, materialView] = await Promise.all([
      loadPredictionAuthorization(predId),
      loadCorrectionMaterials(predId),
    ])
    auth.value = authView as AnyRecord
    materials.value = materialView as AnyRecord
    state.value = 'ready'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '详情读取失败'
    state.value = 'error'
  }
}

async function submitReview() {
  submitting.value = true
  actionMessage.value = ''
  try {
    const result = await createReviewFromPrediction(predId, { ...reviewForm })
    lastOk.value = result.ok
    actionMessage.value = result.ok
      ? `已发起复核，登记编号 ${result.entry?.登记编号 ?? result.entry?.id ?? ''}`
      : result.message
    if (result.ok) {
      reviewForm.复核意见 = ''
      reviewForm.最终类别 = ''
      await reload()
    }
  } catch (error) {
    lastOk.value = false
    actionMessage.value = error instanceof Error ? error.message : '发起复核失败'
  } finally {
    submitting.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.detail-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }
.detail-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 16px; margin-bottom: 14px; }
.detail-card h3 { margin: 0 0 10px; font-size: 15px; }
.kv-list { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; }
.kv-list dt { color: var(--muted); font-size: 12px; }
.kv-list dd { margin: 0; font-size: 13px; }
.hint { color: var(--muted); font-size: 12px; margin: 10px 0 0; }
.grant-history { padding-left: 18px; font-size: 12px; color: var(--muted); }
.review-form { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.review-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.review-form input { padding: 8px; border: 1px solid #9eafa4; border-radius: 6px; min-width: 180px; }
</style>
