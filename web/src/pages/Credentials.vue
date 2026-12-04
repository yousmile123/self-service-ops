<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">凭证管理</div>
        <div class="page-subtitle">口令加密入库 · 明文查看需二次确认并写审计</div>
      </div>
      <el-button type="primary" @click="openCreate">新增凭证</el-button>
    </div>

    <div class="page-card" style="padding:16px">
      <el-table :data="rows" size="small" style="width:100%">
        <el-table-column prop="id" label="#" width="50" />
        <el-table-column prop="name" label="凭证名称" width="180" />
        <el-table-column prop="username" label="用户名" width="120" />
        <el-table-column prop="password_mask" label="口令" width="140">
          <template #default="{ row }">
            <code>{{ row.password_mask }}</code>
            <el-button link type="primary" size="small" @click="reveal(row)">查看</el-button>
          </template>
        </el-table-column>
        <el-table-column label="特权密码" width="90">
          <template #default="{ row }"><el-tag size="small" :type="row.enable_set ? 'success' : 'info'">{{ row.enable_set ? '已设置' : '无' }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="ssh_port" label="SSH 端口" width="90" />
        <el-table-column prop="protocol_priority" label="协议优先" width="100">
          <template #default="{ row }">{{ row.protocol_priority === 'cli' ? 'CLI' : 'NETCONF' }}</template>
        </el-table-column>
        <el-table-column prop="timeout" label="超时(s)" width="80" />
        <el-table-column prop="retries" label="重试" width="70" />
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openTest(row)">试连</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- SSH 试连：用真实驱动验证账号密码，不受演示模式影响 -->
    <el-dialog v-model="testVisible" title="SSH 试连校验" width="560px" destroy-on-close>
      <div class="select-hint">使用凭证「{{ testForm.name }}」（{{ testForm.username }} :{{ testForm.ssh_port }}）登录目标设备，执行 display version 验证。</div>
      <el-form label-position="top" size="small">
        <el-row :gutter="12">
          <el-col :span="16"><el-form-item label="目标设备管理 IP"><el-input v-model="testForm.host" placeholder="如 10.0.0.11" /></el-form-item></el-col>
          <el-col :span="8"><el-form-item label="设备厂商">
            <el-select v-model="testForm.vendor" style="width:100%" filterable allow-create default-first-option placeholder="选择或输入自定义厂商">
              <el-option label="华为" value="huawei" /><el-option label="H3C" value="h3c" />
            </el-select>
          </el-form-item></el-col>
        </el-row>
      </el-form>
      <div v-if="testOutput" class="code-block" style="max-height:220px;margin-top:10px">{{ testOutput }}</div>
      <template #footer>
        <el-button @click="testVisible = false">关闭</el-button>
        <el-button type="primary" :loading="testing" @click="doTest">开始试连</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="drawer" :title="editing ? '编辑凭证' : '新增凭证'" size="480px">
      <el-form :model="form" label-position="top" size="small">
        <el-form-item label="凭证名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="用户名"><el-input v-model="form.username" /></el-form-item>
        <el-form-item label="密码"><el-input v-model="form.password" type="password" show-password placeholder="留空表示不修改" /></el-form-item>
        <el-form-item label="特权密码 (enable)"><el-input v-model="form.enable_password" type="password" show-password placeholder="留空表示不修改" /></el-form-item>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="SSH 端口"><el-input-number v-model="form.ssh_port" :min="1" :max="65535" style="width:100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="协议优先级">
            <el-select v-model="form.protocol_priority" style="width:100%">
              <el-option label="CLI 优先" value="cli" /><el-option label="NETCONF 优先" value="netconf" />
            </el-select>
          </el-form-item></el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="超时(秒)"><el-input-number v-model="form.timeout" :min="5" style="width:100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="重试次数"><el-input-number v-model="form.retries" :min="0" :max="5" style="width:100%" /></el-form-item></el-col>
        </el-row>
        <el-form-item label="备注"><el-input v-model="form.note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="drawer = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'

const rows = ref<any[]>([])
const drawer = ref(false)
const testVisible = ref(false)
const testing = ref(false)
const testOutput = ref('')
const testForm = reactive({ host: '', vendor: 'huawei', credential_id: null as number | null, name: '', username: '', ssh_port: 22 })
const editing = ref(false)
const editId = ref<number | null>(null)
const emptyForm = () => ({ name: '', username: '', password: '', enable_password: '', ssh_port: 22,
  protocol_priority: 'cli', timeout: 30, retries: 2, note: '' })
const form = reactive(emptyForm())

async function load() { rows.value = await api.get('/api/credentials') }
function openCreate() { editing.value = false; editId.value = null; Object.assign(form, emptyForm()); drawer.value = true }
function openEdit(row: any) {
  editing.value = true; editId.value = row.id
  Object.assign(form, { name: row.name, username: row.username, password: '', enable_password: '',
    ssh_port: row.ssh_port, protocol_priority: row.protocol_priority, timeout: row.timeout,
    retries: row.retries, note: '' })
  drawer.value = true
}
async function save() {
  if (editing.value && editId.value) {
    await api.put(`/api/credentials/${editId.value}`, { ...form })
    ElMessage.success('已更新')
  } else {
    await api.post('/api/credentials', { ...form })
    ElMessage.success('已创建')
  }
  drawer.value = false; load()
}
function openTest(row: any) {
  Object.assign(testForm, {
    host: '', vendor: 'huawei', credential_id: row.id,
    name: row.name, username: row.username, ssh_port: row.ssh_port,
  })
  testOutput.value = ''
  testVisible.value = true
}
async function doTest() {
  if (!testForm.host.trim()) { ElMessage.warning('请填写目标设备管理 IP'); return }
  testing.value = true
  testOutput.value = '正在连接，请稍候…'
  try {
    const res = await api.post('/api/credentials/test', {
      host: testForm.host.trim(), vendor: testForm.vendor, credential_id: testForm.credential_id,
    })
    testOutput.value = res.ok
      ? `SSH 登录成功，display version 回显：\n${res.output || '(空)'}`
      : `SSH 连接失败：${res.error}`
  } catch (e: any) { testOutput.value = `试连异常：${e.message}` }
  finally { testing.value = false }
}
async function reveal(row: any) {
  await ElMessageBox.confirm('查看明文口令属敏感操作，将写入审计日志。确认继续？', '二次确认', {
    type: 'warning', confirmButtonText: '确认查看',
  })
  // API 客户端不支持自定义头，直接 fetch
  const token = localStorage.getItem('ops_token')
  const r = await fetch(`/api/credentials/${row.id}/reveal`, { headers: { Authorization: `Bearer ${token}`, 'X-Confirm': 'true' } })
  const data = await r.json()
  if (data.code === 0) {
    await ElMessageBox.alert(`用户名：${data.data.username}\n密码：${data.data.password}`, '凭证明文', { type: 'info' })
  } else { ElMessage.error(data.message) }
}
onMounted(load)
</script>
