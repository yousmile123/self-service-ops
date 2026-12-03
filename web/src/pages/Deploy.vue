<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">作业中心</div>
        <div class="page-subtitle">变更执行 · 预演—执行—校验—回滚 四段式</div>
      </div>
      <div class="toolbar">
        <el-select v-model="filterType" placeholder="全部类型" clearable style="width:130px" @change="load">
          <el-option label="配置下发" value="deploy" /><el-option label="批量巡检" value="inspect" />
          <el-option label="配置备份" value="backup" /><el-option label="回滚" value="rollback" />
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
        <el-table-column label="进度矩阵" min-width="220">
          <template #default="{ row }">
            <div class="device-matrix" v-if="matrix[row.id]">
              <div v-for="it in matrix[row.id]" :key="it.id" class="device-cell" :class="it.status"
                   :title="`${it.device_name}: ${it.status}`">{{ it.device_name.slice(-2) }}</div>
            </div>
            <span v-else style="color:var(--text-sub)">{{ row.device_count }} 台</span>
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
          <el-button type="danger" plain @click="rollback">一键回滚</el-button>
          <el-button @click="loadDetail">刷新</el-button>
        </div>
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
          <el-table-column prop="error" label="错误" min-width="160">
            <template #default="{ row }"><span class="state-abnormal">{{ row.error }}</span></template>
          </el-table-column>
        </el-table>

        <template v-if="selectedItem">
          <div class="section-title">配置 Diff · {{ selectedItem.device_name }}</div>
          <div class="code-block" style="max-height:180px">{{ selectedItem.diff || '（无差异）' }}</div>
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
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, subscribeSSE } from '../api'
import StatusTag from '../components/StatusTag.vue'

const rows = ref<any[]>([])
const matrix = ref<Record<number, any[]>>({})
const total = ref(0)
const page = ref(1)
const filterType = ref('')
const filterStatus = ref('')
const detailVisible = ref(false)
const detail = ref<any>(null)
const selectedItem = ref<any>(null)
const logs = ref<any[]>([])
let unsub: (() => void) | null = null
let timer: number | undefined

function typeLabel(t: string) { return ({ deploy: '配置下发', inspect: '批量巡检', backup: '配置备份', rollback: '回滚' } as any)[t] || t }
function formatTime(t: string) { return t ? t.replace('T',' ').slice(0,19) : '' }

async function load() {
  const res = await api.get(`/api/jobs?type=${filterType.value}&status=${filterStatus.value}&page=${page.value}&size=20`)
  rows.value = res.items
  total.value = res.total
  for (const job of res.items) {
    const d = await api.get(`/api/jobs/${job.id}`)
    matrix.value[job.id] = d.items
  }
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
async function rollback() {
  if (!detail.value) return
  await ElMessageBox.confirm('确认将本作业涉及的设备回滚到变更前快照？回滚本身也走作业与审计。', '回滚确认', { type: 'warning' })
  const res = await api.post(`/api/jobs/${detail.value.id}/rollback`)
  ElMessage.success(`回滚作业 #${res.rollback_job_id} 已提交`)
  detailVisible.value = false
  load()
}
onMounted(() => { load(); timer = window.setInterval(load, 8000) })
onUnmounted(() => { if (timer) clearInterval(timer); if (unsub) unsub() })
</script>
