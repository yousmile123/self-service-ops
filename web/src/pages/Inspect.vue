<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">巡检中心</div>
        <div class="page-subtitle">批量采集 · 四态判定 · 基线对比 · 报告输出</div>
      </div>
      <el-button type="primary" @click="runVisible = true">发起巡检</el-button>
    </div>

    <el-row :gutter="12">
      <el-col :span="16">
        <div class="page-card" style="padding:16px">
          <div class="section-title">巡检批次</div>
          <el-table :data="runs" size="small" highlight-current-row @current-change="selectRun">
            <el-table-column prop="id" label="#" width="50" />
            <el-table-column prop="status" label="状态" width="90">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column prop="total" label="设备数" width="75" />
            <el-table-column label="正常" width="70">
              <template #default="{ row }"><span class="state-normal">{{ row.normal }}</span></template>
            </el-table-column>
            <el-table-column label="关注" width="70">
              <template #default="{ row }"><span class="state-attention">{{ row.attention }}</span></template>
            </el-table-column>
            <el-table-column label="异常" width="70">
              <template #default="{ row }"><span class="state-abnormal">{{ row.abnormal }}</span></template>
            </el-table-column>
            <el-table-column label="不可达" width="75">
              <template #default="{ row }"><span class="state-unreachable">{{ row.unreachable }}</span></template>
            </el-table-column>
            <el-table-column label="创建时间" width="150">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <el-pagination v-model:current-page="page" :page-size="20" :total="total"
                         layout="total, prev, pager, next" @change="loadRuns" />
        </div>
      </el-col>
      <el-col :span="8">
        <div class="page-card" style="padding:16px">
          <div class="section-title">本批次汇总</div>
          <template v-if="detail">
            <div class="kpi-row" style="grid-template-columns:repeat(2,1fr)">
              <div class="kpi-card"><div class="k-label">正常</div><div class="k-value state-normal">{{ detail.normal }}</div></div>
              <div class="kpi-card"><div class="k-label">关注</div><div class="k-value state-attention">{{ detail.attention }}</div></div>
              <div class="kpi-card"><div class="k-label">异常</div><div class="k-value state-abnormal">{{ detail.abnormal }}</div></div>
              <div class="kpi-card"><div class="k-label">不可达</div><div class="k-value state-unreachable">{{ detail.unreachable }}</div></div>
            </div>
            <el-button type="primary" plain style="width:100%" @click="openReport">查看 HTML 报告</el-button>
          </template>
          <div v-else class="empty-hint">选择批次查看汇总</div>
        </div>
      </el-col>
    </el-row>

    <div class="page-card" style="padding:16px;margin-top:12px" v-if="detail">
      <div class="section-title">巡检结果明细</div>
      <el-table :data="detail.results" size="small" style="width:100%">
        <el-table-column prop="device_name" label="设备" width="140" />
        <el-table-column prop="item_name" label="巡检项" width="180" />
        <el-table-column prop="state" label="状态" width="90">
          <template #default="{ row }"><StatusTag :status="row.state" /></template>
        </el-table-column>
        <el-table-column prop="value" label="实测值" width="140" />
        <el-table-column prop="message" label="判定说明" min-width="220" />
        <el-table-column label="劣化" width="70">
          <template #default="{ row }"><el-tag v-if="row.degraded" type="danger" size="small">劣化</el-tag><span v-else>—</span></template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="runVisible" title="发起批量巡检" width="560px">
      <el-form label-position="top" size="small">
        <el-form-item label="巡检模板">
          <el-select v-model="runForm.tpl_id" style="width:100%">
            <el-option v-for="t in tpls" :key="t.id" :label="`${t.name} (${t.item_count} 项)`" :value="t.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="巡检范围">
          <el-select v-model="runForm.device_ids" multiple filterable style="width:100%" placeholder="选择设备">
            <el-option v-for="d in devices" :key="d.id" :label="`${d.name} (${d.mgmt_ip})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="并发数"><el-input-number v-model="runForm.concurrency" :min="1" :max="30" style="width:100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="runVisible = false">取消</el-button>
        <el-button type="primary" @click="submitRun">提交巡检</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const runs = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const detail = ref<any>(null)
const tpls = ref<any[]>([])
const devices = ref<any[]>([])
const runVisible = ref(false)
const runForm = ref({ tpl_id: 1, device_ids: [] as number[], concurrency: 10 })
let timer: number | undefined

function formatTime(t: string) { return t ? t.replace('T',' ').slice(0,19) : '' }
async function loadRuns() {
  const res = await api.get(`/api/inspect/runs?page=${page.value}&size=20`)
  runs.value = res.items; total.value = res.total
}
async function selectRun(row: any) {
  if (!row) return
  detail.value = await api.get(`/api/inspect/runs/${row.id}`)
}
async function submitRun() {
  if (!runForm.value.tpl_id || !runForm.value.device_ids.length) { ElMessage.warning('请选择模板与设备'); return }
  await api.post('/api/inspect/runs', runForm.value)
  ElMessage.success('巡检作业已提交')
  runVisible.value = false
  loadRuns()
}
async function openReport() {
  if (!detail.value) return
  await api.post(`/api/inspect/runs/${detail.value.id}/report`)
  window.open(`/api/inspect/runs/${detail.value.id}/report`, '_blank')
}
onMounted(async () => {
  loadRuns()
  tpls.value = await api.get('/api/inspect/templates')
  devices.value = (await api.get('/api/assets?size=200')).items
  timer = window.setInterval(loadRuns, 8000)
})
</script>
