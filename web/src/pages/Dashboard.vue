<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">总览</div>
        <div class="page-subtitle">设备态势、风险待办与今日作业</div>
      </div>
      <div class="toolbar">
        <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
        <el-button type="primary" plain :icon="Plus" @click="$router.push('/assets')">纳管设备</el-button>
      </div>
    </div>

    <!-- KPI：设备规模 / 在线 / 待处理 / 备份覆盖 / 作业 -->
    <div class="kpi-row" style="grid-template-columns:repeat(5,1fr)">
      <div class="kpi-card kpi-click" @click="$router.push('/assets')">
        <div class="k-head"><span class="k-label">设备总数</span><el-icon class="k-icon"><Monitor /></el-icon></div>
        <div class="k-value">{{ d.total || 0 }}</div>
        <div class="k-sub">华为 {{ d.huawei || 0 }} · H3C {{ d.h3c || 0 }} · 其他 {{ d.other || 0 }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="go('/assets', 'online')">
        <div class="k-head"><span class="k-label">在线率</span><el-icon class="k-icon"><CircleCheck /></el-icon></div>
        <div class="k-value" :class="d.online_rate >= 90 ? 'state-normal' : 'state-attention'">{{ d.online_rate || 0 }}%</div>
        <div class="k-sub">在线 {{ d.online || 0 }} / 已检测 {{ (d.total || 0) - (d.unknown || 0) }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="go('/assets', 'problem')">
        <div class="k-head"><span class="k-label">待处理异常</span><el-icon class="k-icon"><Warning /></el-icon></div>
        <div class="k-value" :class="d.problem ? 'state-abnormal' : 'state-normal'">{{ d.problem || 0 }}</div>
        <div class="k-sub">连接失败 {{ d.offline || 0 }} · 采集异常 {{ d.error || 0 }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="$router.push('/backup')">
        <div class="k-head"><span class="k-label">备份覆盖</span><el-icon class="k-icon"><Files /></el-icon></div>
        <div class="k-value" :class="d.never_backed ? 'state-attention' : 'state-normal'">{{ d.backup_rate || 0 }}%</div>
        <div class="k-sub">已备份 {{ d.backed_up || 0 }} · 未备份 {{ d.never_backed || 0 }}</div>
      </div>
      <div class="kpi-card kpi-click" @click="$router.push('/deploy')">
        <div class="k-head"><span class="k-label">运行中下发</span><el-icon class="k-icon"><Operation /></el-icon></div>
        <div class="k-value" :class="jobs.running ? 'state-attention' : ''">{{ jobs.running || 0 }}</div>
        <div class="k-sub">今日 {{ jobs.today || 0 }} 个 · 失败 {{ jobs.failed_today || 0 }}</div>
      </div>
    </div>

    <el-row :gutter="12">
      <!-- 设备健康 -->
      <el-col :span="16">
        <div class="page-card" style="padding:16px;height:100%">
          <div class="card-head">
            <span class="section-title" style="margin:0">设备健康</span>
            <span class="muted" style="margin:0">共 {{ d.total || 0 }} 台 · 已检测 {{ (d.total || 0) - (d.unknown || 0) }} 台</span>
          </div>

          <div class="health-bar">
            <div v-for="s in healthSegs" :key="s.key" class="health-seg"
                 :style="{ width: s.pct + '%', background: s.color }" :title="`${s.name} ${s.value} 台`"></div>
            <div v-if="!d.total" class="health-seg" style="width:100%;background:var(--border)"></div>
          </div>
          <div class="health-legend">
            <div v-for="s in healthSegs" :key="s.key" class="legend-item" @click="go('/assets', s.filter)">
              <i :style="{ background: s.color }"></i>
              <span class="lg-name">{{ s.name }}</span>
              <span class="lg-num">{{ s.value }}</span>
            </div>
          </div>

          <el-empty v-if="!d.total" description="还没有设备，先到「资源管理」纳管一台" :image-size="60" />

          <div class="dist-grid">
            <div>
              <div class="sub-head">按角色分布</div>
              <div v-if="roleDist.length" class="mini-bars">
                <div v-for="r in roleDist" :key="r.key" class="mini-bar-row">
                  <span class="mb-name">{{ r.name }}</span>
                  <div class="mb-track"><div class="mb-fill" :style="{ width: barPct(r.value) + '%' }"></div></div>
                  <span class="mb-num">{{ r.value }}</span>
                </div>
              </div>
              <div v-else class="muted" style="margin:0">暂无数据</div>
            </div>
            <div>
              <div class="sub-head">按厂商分布</div>
              <div v-if="vendorDist.length" class="mini-bars">
                <div v-for="v in vendorDist" :key="v.key" class="mini-bar-row">
                  <span class="mb-name">{{ v.name }}</span>
                  <div class="mb-track"><div class="mb-fill alt" :style="{ width: vendorPct(v.value) + '%' }"></div></div>
                  <span class="mb-num">{{ v.value }}</span>
                </div>
              </div>
              <div v-else class="muted" style="margin:0">暂无数据</div>
            </div>
          </div>

          <template v-if="risks.unreachable && risks.unreachable.length">
            <div class="sub-head">连接异常设备（最近检测在前）</div>
            <div class="risk-table">
              <div v-for="r in risks.unreachable" :key="r.id" class="risk-row">
                <span class="risk-name">{{ r.name }}</span>
                <span class="risk-ip">{{ r.mgmt_ip }}</span>
                <span class="risk-time">{{ r.last_check_at ? r.last_check_at.slice(5) : '未检测' }}</span>
                <span class="risk-err" :title="r.last_error">{{ r.last_error || '未返回失败原因' }}</span>
              </div>
            </div>
          </template>
        </div>
      </el-col>

      <!-- 待办 -->
      <el-col :span="8">
        <div class="page-card" style="padding:16px;height:100%">
          <div class="card-head">
            <span class="section-title" style="margin:0">待办事项</span>
            <span class="muted" style="margin:0">按风险排序</span>
          </div>
          <div class="todo-list">
            <div class="todo-item" @click="go('/assets', 'problem')">
              <div class="todo-main">
                <div class="todo-title">连接失败 / 采集异常设备</div>
                <div class="todo-desc">{{ riskNames.offline || '全部正常，无需处理' }}</div>
              </div>
              <span class="todo-num" :class="d.problem ? 'state-abnormal' : 'state-normal'">{{ d.problem || 0 }}</span>
            </div>
            <div class="todo-item" @click="$router.push('/backup')">
              <div class="todo-main">
                <div class="todo-title">未做过配置备份</div>
                <div class="todo-desc">{{ riskNames.unbacked || '所有设备都有配置快照' }}</div>
              </div>
              <span class="todo-num" :class="risks.unbacked_total ? 'state-attention' : 'state-normal'">{{ risks.unbacked_total || 0 }}</span>
            </div>
            <div class="todo-item" @click="$router.push('/assets')">
              <div class="todo-main">
                <div class="todo-title">未配置登录凭证</div>
                <div class="todo-desc">没有凭证无法 SSH 采集、下发与备份</div>
              </div>
              <span class="todo-num" :class="risks.unmanaged_total ? 'state-attention' : 'state-normal'">{{ risks.unmanaged_total || 0 }}</span>
            </div>
            <div class="todo-item" @click="$router.push('/assets')">
              <div class="todo-main">
                <div class="todo-title">维保 90 天内到期</div>
                <div class="todo-desc">{{ riskNames.warranty || '暂无临近到期的设备' }}</div>
              </div>
              <span class="todo-num" :class="risks.warranty_total ? 'state-attention' : 'state-normal'">{{ risks.warranty_total || 0 }}</span>
            </div>
            <div class="todo-item" @click="$router.push('/inspect')">
              <div class="todo-main">
                <div class="todo-title">最近一次巡检异常项</div>
                <div class="todo-desc">{{ inspect.at ? `巡检时间 ${inspect.at}` : '还没有执行过巡检' }}</div>
              </div>
              <span class="todo-num" :class="inspect.abnormal ? 'state-abnormal' : 'state-normal'">{{ inspect.abnormal || 0 }}</span>
            </div>
          </div>

          <div class="sub-head">快速入口</div>
          <div class="quick-actions">
            <el-button plain size="small" @click="$router.push('/deploy/wizard')">批量下发</el-button>
            <el-button plain size="small" @click="$router.push('/inspect')">批量巡检</el-button>
            <el-button plain size="small" @click="$router.push('/backup')">配置备份</el-button>
            <el-button plain size="small" @click="$router.push('/topo')">拓扑</el-button>
          </div>
        </div>
      </el-col>
    </el-row>

    <el-row :gutter="12" style="margin-top:12px">
      <!-- 最近下发 -->
      <el-col :span="16">
        <div class="page-card" style="padding:16px;height:100%">
          <div class="card-head">
            <span class="section-title" style="margin:0">最近下发</span>
            <el-button link type="primary" size="small" @click="$router.push('/deploy')">查看全部</el-button>
          </div>
          <el-table :data="jobs.recent" size="small" style="width:100%" @row-click="gotoJob">
            <el-table-column prop="id" label="#" width="50" />
            <el-table-column prop="type_label" label="类型" width="86" />
            <el-table-column prop="status" label="状态" width="92">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column prop="device_count" label="设备数" width="70" />
            <el-table-column label="成功" width="70">
              <template #default="{ row }"><span class="state-normal">{{ row.success_count }}</span></template>
            </el-table-column>
            <el-table-column label="失败" width="70">
              <template #default="{ row }">
                <span :class="row.fail_count ? 'state-abnormal' : ''">{{ row.fail_count }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="operator" label="操作人" width="86" />
            <el-table-column prop="created_at" label="创建时间" />
            <template #empty><el-empty description="还没有作业记录" :image-size="60" /></template>
          </el-table>
        </div>
      </el-col>

      <!-- 备份 / 巡检 -->
      <el-col :span="8">
        <div class="page-card" style="padding:16px;height:100%">
          <div class="card-head">
            <span class="section-title" style="margin:0">备份与巡检</span>
          </div>
          <div class="info-row">
            <span class="muted" style="margin:0">最近备份</span>
            <span v-if="backup.last">{{ backup.last.at }} · {{ backup.last.device_name }}</span>
            <span v-else class="state-attention">还没有备份</span>
          </div>
          <div class="info-row">
            <span class="muted" style="margin:0">近 7 天快照</span>
            <span>{{ backup.snaps_week || 0 }} 份</span>
          </div>
          <div class="info-row">
            <span class="muted" style="margin:0">最近巡检</span>
            <span v-if="inspect.at">{{ inspect.at }} · {{ inspect.total }} 台设备</span>
            <span v-else class="muted" style="margin:0">未执行</span>
          </div>
          <div class="ig-caption">巡检项结果（按检查项统计）</div>
          <div class="inspect-grid">
            <div class="ig-item"><div class="ig-num state-normal">{{ inspect.normal || 0 }}</div><div class="ig-label">正常</div></div>
            <div class="ig-item"><div class="ig-num state-attention">{{ inspect.attention || 0 }}</div><div class="ig-label">关注</div></div>
            <div class="ig-item"><div class="ig-num state-abnormal">{{ inspect.abnormal || 0 }}</div><div class="ig-label">异常</div></div>
            <div class="ig-item"><div class="ig-num">{{ inspect.unreachable || 0 }}</div><div class="ig-label">不可达</div></div>
          </div>
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Refresh, Plus, Monitor, CircleCheck, Warning, Files, Operation } from '@element-plus/icons-vue'
import { api } from '../api'
import StatusTag from '../components/StatusTag.vue'

const router = useRouter()
const loading = ref(false)
const d = ref<any>({})
const jobs = ref<any>({ recent: [] })
const risks = ref<any>({ unreachable: [], unbacked: [], unbacked_total: 0, unmanaged_total: 0 })
const inspect = ref<any>({})
const backup = ref<any>({})
const roleDist = ref<any[]>([])
const vendorDist = ref<any[]>([])

/** 健康条：只保留 4 段，颜色贴合状态语义（异常红 / 失败灰 / 未检测浅灰） */
const healthSegs = computed(() => {
  const total = d.value.total || 0
  const raw = [
    { key: 'online', name: '在线', value: d.value.online || 0, color: 'var(--normal)', filter: 'online' },
    { key: 'error', name: '采集异常', value: d.value.error || 0, color: 'var(--abnormal)', filter: 'error' },
    { key: 'offline', name: '连接失败', value: d.value.offline || 0, color: 'var(--offline)', filter: 'offline' },
    { key: 'unknown', name: '未检测', value: d.value.unknown || 0, color: 'var(--border)', filter: 'unknown' },
  ]
  return raw.map((s) => ({ ...s, pct: total ? (s.value / total) * 100 : 0 }))
})
const maxRole = computed(() => Math.max(1, ...roleDist.value.map((r) => r.value)))
const maxVendor = computed(() => Math.max(1, ...vendorDist.value.map((r) => r.value)))
function barPct(v: number) {
  return Math.round((v / maxRole.value) * 100)
}
function vendorPct(v: number) {
  return Math.round((v / maxVendor.value) * 100)
}
const riskNames = computed(() => {
  const un = (risks.value.unreachable || []).map((x: any) => x.name)
  const nb = (risks.value.unbacked || []).map((x: any) => x.name)
  const wa = (risks.value.warranty || []).map((x: any) => `${x.name}（${x.warranty_until.slice(5)}）`)
  return {
    offline: un.length ? un.join('、') + (risks.value.unreachable.length >= 6 ? ' 等' : '') : '',
    unbacked: nb.length ? nb.join('、') + (nb.length >= 6 ? ' 等' : '') : '',
    warranty: wa.length ? wa.join('、') + (wa.length >= 6 ? ' 等' : '') : '',
  }
})

function go(path: string, status?: string) {
  router.push({ path, query: status ? { status } : {} })
}
function gotoJob() {
  router.push('/deploy')
}
async function load() {
  loading.value = true
  try {
    const res = await api.get('/api/dashboard/summary')
    d.value = res.devices || {}
    jobs.value = res.jobs || { recent: [] }
    risks.value = res.risks || {}
    inspect.value = res.inspect || {}
    backup.value = res.backup || {}
    roleDist.value = res.role_dist || []
    vendorDist.value = res.vendor_dist || []
  } finally { loading.value = false }
}
onMounted(load)
</script>

<style scoped>
.card-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.health-bar { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--bg-soft); }
.health-seg { height: 100%; transition: width .3s; }
.health-legend { display: flex; flex-wrap: wrap; gap: 8px 22px; margin: 12px 0 4px; }
.legend-item { display: flex; align-items: center; gap: 6px; cursor: pointer; }
.legend-item i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
.lg-name { font-size: 12px; color: var(--text-sub); }
.lg-num { font-size: 13px; font-weight: 600; }
.sub-head { font-size: 12px; color: var(--text-sub); margin: 14px 0 8px; padding-top: 12px; border-top: 1px dashed var(--border); }
.dist-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
.dist-grid .sub-head:first-child { margin-top: 4px; }
.mini-bars { display: flex; flex-direction: column; gap: 8px; }
.mini-bar-row { display: flex; align-items: center; gap: 10px; }
.mb-name { width: 68px; font-size: 12px; color: var(--text-sub); }
.mb-track { flex: 1; height: 6px; background: var(--bg-soft); border-radius: 3px; overflow: hidden; }
.mb-fill { height: 100%; background: var(--primary); border-radius: 3px; opacity: .8; }
.mb-fill.alt { background: var(--normal); }
.mb-num { width: 28px; text-align: right; font-size: 12px; font-weight: 600; }

.risk-table { display: flex; flex-direction: column; }
.risk-row { display: flex; align-items: center; gap: 10px; font-size: 12px; padding: 6px 0; border-bottom: 1px dashed var(--border); }
.risk-row:last-child { border-bottom: none; }
.risk-name { width: 110px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.risk-ip { width: 118px; color: var(--text-sub); font-family: Consolas, monospace; font-size: 11px; }
.risk-time { width: 86px; color: var(--text-sub); font-size: 11px; }
.risk-err { flex: 1; color: var(--abnormal); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.todo-list { display: flex; flex-direction: column; }
.todo-item { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px dashed var(--border); cursor: pointer; }
.todo-item:last-child { border-bottom: none; }
.todo-item:hover .todo-title { color: var(--primary); }
.todo-main { flex: 1; min-width: 0; }
.todo-title { font-size: 13px; font-weight: 500; }
.todo-desc { font-size: 11px; color: var(--text-sub); margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.todo-num { font-size: 20px; font-weight: 600; }
.quick-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.quick-actions .el-button { margin: 0; }

.info-row { display: flex; align-items: center; justify-content: space-between; font-size: 12px; padding: 7px 0; border-bottom: 1px dashed var(--border); gap: 10px; }
.info-row > span:last-child { text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.inspect-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 8px; }
.ig-caption { font-size: 11px; color: var(--text-sub); margin-top: 14px; }
.ig-item { text-align: center; padding: 8px 4px; background: var(--bg-soft); border-radius: var(--radius-card); }
.ig-num { font-size: 18px; font-weight: 600; }
.ig-label { font-size: 11px; color: var(--text-sub); margin-top: 2px; }
</style>
