<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">配置下发</div>
        <div class="page-subtitle">批量下发配置 · 预演—执行—校验—回滚；巡检、备份进度请到各自中心查看</div>
      </div>
      <div class="toolbar">
        <el-select v-model="filterType" placeholder="全部下发记录" clearable style="width:140px" @change="load">
          <el-option label="配置下发" value="deploy" /><el-option label="回滚" value="rollback" />
        </el-select>
        <el-select v-model="filterStatus" placeholder="全部状态" clearable style="width:130px" @change="load">
          <el-option v-for="s in ['pending','dryrun','running','success','partial','failed','aborted']" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button type="primary" @click="$router.push('/deploy/wizard')">发起下发</el-button>
      </div>
    </div>

    <div class="page-card" style="padding:16px">
      <el-table :data="rows" size="small" style="width:100%" @row-click="openDetail">
        <el-table-column prop="id" label="#" width="55" />
        <el-table-column prop="type" label="类型" width="90">
          <template #default="{ row }">{{ typeLabel(row.type) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="进度" min-width="200">
          <template #default="{ row }">
            <div class="job-progress">
              <el-progress :percentage="progressOf(row)" :show-text="false" :stroke-width="8"
                           :status="progressStatus(row)" style="flex:1" />
              <span class="job-progress-text">{{ row.success_count + row.fail_count }} / {{ row.device_count }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="成功/失败" width="100">
          <template #default="{ row }">
            <span class="state-normal">{{ row.success_count }}</span> / <span class="state-abnormal">{{ row.fail_count }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="mode" label="放量" width="80">
          <template #default="{ row }">{{ row.mode === 'gray' ? '灰度' : '全量' }}</template>
        </el-table-column>
        <el-table-column prop="operator" label="操作人" width="90" />
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="danger" size="small" :icon="Delete" @click.stop="removeJob(row)">删除记录</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination v-model:current-page="page" :page-size="20" :total="total"
                     layout="total, prev, pager, next" @change="load" />
    </div>

    <!-- 作业详情抽屉 -->
    <el-drawer v-model="detailVisible" title="作业详情" size="760px">
      <template v-if="detail">
        <div class="kpi-row" style="grid-template-columns:repeat(4,1fr)">
          <div class="kpi-card"><div class="k-label">状态</div><div class="k-value" style="font-size:16px"><StatusTag :status="detail.status" /></div></div>
          <div class="kpi-card"><div class="k-label">设备数</div><div class="k-value">{{ detail.device_count }}</div></div>
          <div class="kpi-card"><div class="k-label">成功</div><div class="k-value state-normal">{{ detail.success_count }}</div></div>
          <div class="kpi-card"><div class="k-label">失败</div><div class="k-value state-abnormal">{{ detail.fail_count }}</div></div>
        </div>
        <div style="display:flex;gap:8px;margin-bottom:12px">
          <el-button type="primary" plain :icon="VideoPlay" @click="replayRef?.open(detail.id)">进度回放</el-button>
          <el-button type="danger" plain @click="rollback">一键回滚</el-button>
          <el-button v-if="detail.can_resume" type="warning" plain @click="resume">
            续跑未成功设备（{{ detail.retryable_count }}）
          </el-button>
          <el-button v-if="canAbort" type="danger" @click="abortJob">中止作业</el-button>
          <el-button @click="loadDetail">刷新</el-button>
        </div>
        <el-alert v-if="detail.abort_reason" :title="`执行已中止：${detail.abort_reason}`"
                  type="warning" :closable="false" show-icon style="margin-bottom:12px" />
        <div class="section-title">设备执行矩阵</div>
        <div class="device-matrix" style="margin-bottom:16px">
          <div v-for="it in detail.items" :key="it.id" class="device-cell" :class="it.status"
               :title="`${it.device_name}: ${it.status}`" @click="selectItem(it)">{{ it.device_name.slice(-2) }}</div>
        </div>

        <div class="section-title">设备子项</div>
        <el-table :data="detail.items" size="small" highlight-current-row @current-change="selectItem">
          <el-table-column prop="device_name" label="设备" width="130" />
          <el-table-column prop="mgmt_ip" label="管理 IP" width="120" />
          <el-table-column prop="status" label="状态" width="90">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="快照" width="70">
            <template #default="{ row }">{{ row.snapshot_id ? '#' + row.snapshot_id : '—' }}</template>
          </el-table-column>
          <el-table-column prop="error" label="错误" min-width="300" show-overflow-tooltip>
            <template #default="{ row }"><span class="state-abnormal">{{ row.error }}</span></template>
          </el-table-column>
        </el-table>

        <template v-if="selectedItem">
          <div class="section-title">配置 Diff · {{ selectedItem.device_name }}</div>
          <div class="code-block" style="max-height:180px">{{ selectedItem.diff || diffEmptyHint }}</div>
          <div class="section-title">交互日志（行级留痕）</div>
          <div class="code-block" style="max-height:320px">
            <div v-for="log in logs" :key="log.seq" :class="log.direction">
              <span style="color:#6B7280">{{ log.seq.toString().padStart(3,'0') }}</span> [{{ log.direction }}] {{ log.content }}
            </div>
            <div v-if="!logs.length" style="color:#6B7280">暂无日志</div>
          </div>
        </template>
      </template>
    </el-drawer>

    <JobReplay ref="replayRef" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { VideoPlay, Delete } from '@element-plus/icons-vue'
import { api, subscribeSSE } from '../api'
import StatusTag from '../components/StatusTag.vue'
import JobReplay from '../components/JobReplay.vue'

const rows = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const filterType = ref('')
const filterStatus = ref('')
const detailVisible = ref(false)
const detail = ref<any>(null)
const selectedItem = ref<any>(null)
const logs = ref<any[]>([])
const replayRef = ref<any>(null)
// diff 为空≠没下发：设备上本来就有这些配置时前后快照一致。原本文案只写「无差异」，
// 用户会以为命令没执行，这里把两种情况说清楚。
const diffEmptyHint = '（下发前后配置一致：设备上已有相同配置，或本次命令未改变运行配置。命令是否执行成功请看上方状态与下方交互日志）'
// 只有还能中止的状态才显示按钮：终态（success/partial/failed/aborted）没意义
const canAbort = computed(() =>
  !!detail.value && ['pending', 'dryrun', 'confirmed', 'running'].includes(detail.value.status))
let unsub: (() => void) | null = null
let timer: number | undefined

function typeLabel(t: string) { return ({ deploy: '配置下发', rollback: '回滚' } as any)[t] || t }
function formatTime(t: string) { return t ? t.replace('T',' ').slice(0,19) : '' }

async function load() {
  // 只取下发与回滚作业：巡检/备份的作业记录归各自中心，不在本页混排
  const types = filterType.value || 'deploy,rollback'
  const res = await api.get(`/api/jobs?type=${types}&status=${filterStatus.value}&page=${page.value}&size=20`)
  rows.value = res.items
  total.value = res.total
}

// 列表只看整体进度，不铺设备格子；设备级矩阵在详情抽屉里
function progressOf(row: any) {
  if (!row.device_count) return 0
  if (row.status === 'success') return 100
  const done = (row.success_count || 0) + (row.fail_count || 0)
  return Math.min(100, Math.round((done / row.device_count) * 100))
}
function progressStatus(row: any) {
  if (row.status === 'success') return 'success'
  if (['failed', 'partial', 'aborted'].includes(row.status)) return 'exception'
  return ''
}
async function loadDetail() {
  if (!detail.value) return
  detail.value = await api.get(`/api/jobs/${detail.value.id}`)
}
async function openDetail(row: any) {
  detail.value = await api.get(`/api/jobs/${row.id}`)
  detailVisible.value = true
  if (unsub) { unsub(); unsub = null }
  unsub = subscribeSSE(`/api/jobs/${row.id}/stream`, {
    progress: () => { loadDetail(); load() },
    item: () => { loadDetail() },
    done: () => { loadDetail(); load() },
    aborted: () => { loadDetail(); load() },
  })
}
async function selectItem(it: any) {
  if (!it) return
  selectedItem.value = it
  logs.value = await api.get(`/api/jobs/items/${it.id}/logs`)
}
async function resume() {
  if (!detail.value) return
  await ElMessageBox.confirm(
    `将重新执行失败/中断的 ${detail.value.retryable_count} 台设备，已成功的设备不会重做。`,
    '续跑确认', { type: 'warning', confirmButtonText: '开始续跑' },
  )
  const res = await api.post(`/api/jobs/${detail.value.id}/resume`)
  ElMessage.success(`已提交续跑：${res.resume_devices} 台设备`)
  await loadDetail()
  load()
}
async function abortJob() {
  if (!detail.value) return
  const running = detail.value.status === 'running'
  await ElMessageBox.confirm(
    running
      ? '作业正在执行。中止后当前这台设备执行完就停，剩下未开始的设备不再下发。已下发的配置不会自动撤销，需要的话请用「一键回滚」。'
      : '中止后本作业作废，未执行的设备标记为「已跳过」。需要重做请重新创建作业。',
    '中止作业', { type: 'warning', confirmButtonText: '确认中止' },
  )
  const res = await api.post(`/api/jobs/${detail.value.id}/abort`)
  ElMessage.success(res.message || '作业已中止')
  await loadDetail()
  load()
}
async function rollback() {
  if (!detail.value) return
  await ElMessageBox.confirm(
    '将按本次下发的命令生成 undo 反向命令，重建一个回滚作业并执行。'
    + '回滚是"尽力恢复"，涉及接口/VLAN 等有依赖的配置建议人工核对后再执行。',
    '回滚确认', { type: 'warning' },
  )
  const res = await api.post(`/api/jobs/${detail.value.id}/rollback`)
  ElMessage.success(`回滚作业 #${res.rollback_job_id} 已提交`)
  detailVisible.value = false
  load()
}
async function removeJob(row: any) {
  await ElMessageBox.confirm(
    `确认删除下发任务 #${row.id} 及其全部执行记录（子项、交互日志、配置快照）？此操作不可恢复。`,
    '删除下发记录', { type: 'warning', confirmButtonText: '确认删除', confirmButtonClass: 'el-button--danger' },
  )
  await api.delete(`/api/jobs/${row.id}`)
  ElMessage.success('下发记录已删除')
  if (detail.value?.id === row.id) { detailVisible.value = false; detail.value = null }
  load()
}
onMounted(() => { load(); timer = window.setInterval(load, 8000) })
onUnmounted(() => { if (timer) clearInterval(timer); if (unsub) unsub() })
</script>

<style scoped>
.job-progress { display: flex; align-items: center; gap: 10px; }
.job-progress-text { font-size: 12px; color: var(--text-sub, #6b7280); white-space: nowrap; min-width: 56px; text-align: right; }
</style>
