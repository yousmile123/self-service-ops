<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">总览</div>
        <div class="page-subtitle">设备态势与今日作业概览</div>
      </div>
      <el-button @click="load">刷新</el-button>
    </div>

    <div class="kpi-row">
      <div class="kpi-card" @click="$router.push('/assets')">
        <div class="k-label">设备总数</div>
        <div class="k-value">{{ stats.total }}</div>
        <div class="k-sub">华为 {{ stats.huawei }} · 华三 {{ stats.h3c }}</div>
      </div>
      <div class="kpi-card" @click="$router.push('/assets')">
        <div class="k-label">在线率</div>
        <div class="k-value state-normal">{{ stats.online_rate }}%</div>
        <div class="k-sub">{{ stats.online }} 在线 / {{ stats.offline }} 离线</div>
      </div>
      <div class="kpi-card">
        <div class="k-label">已纳管</div>
        <div class="k-value">{{ stats.managed }}</div>
        <div class="k-sub">台账已收编设备</div>
      </div>
      <div class="kpi-card" @click="$router.push('/deploy')">
        <div class="k-label">运行中作业</div>
        <div class="k-value" :class="runningJobs > 0 ? 'state-attention' : ''">{{ runningJobs }}</div>
        <div class="k-sub">实时执行中</div>
      </div>
      <div class="kpi-card" @click="$router.push('/inspect')">
        <div class="k-label">巡检异常</div>
        <div class="k-value" :class="abnormalCount > 0 ? 'state-abnormal' : 'state-normal'">{{ abnormalCount }}</div>
        <div class="k-sub">最近一次巡检</div>
      </div>
    </div>

    <el-row :gutter="12">
      <el-col :span="14">
        <div class="page-card" style="padding:16px">
          <div class="section-title">最近作业</div>
          <el-table :data="recentJobs" size="small" style="width:100%" @row-click="gotoJob">
            <el-table-column prop="id" label="#" width="50" />
            <el-table-column prop="type" label="类型" width="80">
              <template #default="{ row }">{{ typeLabel(row.type) }}</template>
            </el-table-column>
            <el-table-column prop="status" label="状态" width="90">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column prop="device_count" label="设备数" width="70" />
            <el-table-column prop="operator" label="操作人" width="90" />
            <el-table-column prop="created_at" label="创建时间">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
      <el-col :span="10">
        <div class="page-card" style="padding:16px">
          <div class="section-title">设备分布</div>
          <div style="display:flex;gap:24px;flex-wrap:wrap;padding:8px 0">
            <div v-for="r in roleDist" :key="r.name" style="min-width:90px">
              <div style="font-size:12px;color:var(--text-sub)">{{ r.name }}</div>
              <div style="font-size:20px;font-weight:600">{{ r.value }}</div>
            </div>
          </div>
          <div class="section-title">快速入口</div>
          <div style="display:flex;flex-direction:column;gap:8px">
            <el-button type="primary" plain @click="$router.push('/deploy/wizard')">发起批量下发</el-button>
            <el-button plain @click="$router.push('/inspect')">执行批量巡检</el-button>
          </div>
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const router = useRouter()
const stats = ref<any>({})
const recentJobs = ref<any[]>([])
const runningJobs = ref(0)
const abnormalCount = ref(0)
const devices = ref<any[]>([])

const roleDist = computed(() => {
  const m: Record<string, number> = {}
  devices.value.forEach((d) => { m[d.role] = (m[d.role] || 0) + 1 })
  const labels: Record<string, string> = { core: '核心层', agg: '汇聚层', access: '接入层' }
  return Object.entries(m).map(([k, v]) => ({ name: labels[k] || k, value: v }))
})

function typeLabel(t: string) {
  return ({ deploy: '配置下发', inspect: '批量巡检', backup: '配置备份', rollback: '回滚' } as any)[t] || t
}
function formatTime(t: string) {
  return t ? t.replace('T', ' ').slice(0, 19) : ''
}
function gotoJob(row: any) {
  router.push('/deploy')
}
async function load() {
  stats.value = await api.get('/api/assets/stats')
  const jobs = await api.get('/api/jobs?size=6')
  recentJobs.value = jobs.items
  runningJobs.value = (await api.get('/api/jobs?status=running&size=1')).total || 0
  devices.value = (await api.get('/api/assets?size=200')).items
  const runs = await api.get('/api/inspect/runs?size=1')
  if (runs.items.length) abnormalCount.value = runs.items[0].abnormal || 0
}
onMounted(load)
</script>
