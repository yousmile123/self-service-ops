<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">备份中心</div>
        <div class="page-subtitle">配置快照 · 变更比对 · 合规基线（P1）</div>
      </div>
      <el-button type="primary" @click="backupVisible = true">立即备份</el-button>
    </div>
    <div class="page-card" style="padding:16px">
      <el-table :data="snapshots" size="small" highlight-current-row @current-change="selectSnap">
        <el-table-column prop="id" label="#" width="55" />
        <el-table-column prop="device_id" label="设备ID" width="90" />
        <el-table-column label="设备名" width="140">
          <template #default="{ row }">{{ deviceName(row.device_id) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" width="110">
          <template #default="{ row }">{{ reasonLabel(row.reason) }}</template>
        </el-table-column>
        <el-table-column prop="job_id" label="作业" width="80">
          <template #default="{ row }">{{ row.job_id ? '#'+row.job_id : '—' }}</template>
        </el-table-column>
        <el-table-column prop="checksum" label="校验值" min-width="150" />
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="viewSnap(row)">查看</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @change="load" />
    </div>

    <el-drawer v-model="snapDrawer" title="配置快照" size="640px">
      <div class="section-title">配置全文</div>
      <div class="code-block" style="max-height:70vh">{{ snapContent }}</div>
    </el-drawer>

    <el-dialog v-model="backupVisible" title="立即备份" width="520px">
      <el-form label-position="top" size="small">
        <el-form-item label="选择设备">
          <el-select v-model="backupForm.device_ids" multiple filterable style="width:100%">
            <el-option v-for="d in devices" :key="d.id" :label="`${d.name} (${d.mgmt_ip})`" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="并发数"><el-input-number v-model="backupForm.concurrency" :min="1" :max="30" style="width:100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="backupVisible = false">取消</el-button>
        <el-button type="primary" @click="submitBackup">执行备份</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
const snapshots = ref<any[]>([]); const devices = ref<any[]>([])
const total = ref(0); const page = ref(1)
const snapDrawer = ref(false); const snapContent = ref('')
const backupVisible = ref(false)
const backupForm = ref({ device_ids: [] as number[], concurrency: 10 })
function formatTime(t: string) { return t ? t.replace('T',' ').slice(0,19) : '' }
function reasonLabel(r: string) { return ({ prechange:'变更前', manual:'手工', daily:'定时' } as any)[r] || r }
function deviceName(id: number) { return devices.value.find((d) => d.id === id)?.name || `#${id}` }
function selectSnap(row: any) { if (row) viewSnap(row) }
async function viewSnap(row: any) {
  const d = await api.get(`/api/backup/snapshots/${row.id}`)
  snapContent.value = d.content; snapDrawer.value = true
}
async function load() {
  const res = await api.get(`/api/backup/snapshots?page=${page.value}&size=20`)
  snapshots.value = res.items; total.value = res.total
}
async function submitBackup() {
  if (!backupForm.value.device_ids.length) { ElMessage.warning('请选择设备'); return }
  await api.post('/api/backup/backup', backupForm.value)
  ElMessage.success('备份作业已提交'); backupVisible.value = false
}
onMounted(async () => { load(); devices.value = (await api.get('/api/assets?size=200')).items })
</script>
