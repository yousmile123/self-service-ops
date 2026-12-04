<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">系统设置</div>
        <div class="page-subtitle">用户管理 · 通知渠道 · 运行信息</div>
      </div>
    </div>
    <el-row :gutter="12">
      <el-col :span="14">
        <div class="page-card" style="padding:16px">
          <div class="section-title">用户管理</div>
          <el-table :data="users" size="small">
            <el-table-column prop="id" label="#" width="50" />
            <el-table-column prop="username" label="用户名" width="120" />
            <el-table-column prop="display_name" label="姓名" width="120" />
            <el-table-column prop="role" label="角色" width="100">
              <template #default="{ row }">{{ roleLabel(row.role) }}</template>
            </el-table-column>
            <el-table-column prop="last_login" label="最近登录" width="150" />
            <el-table-column label="状态" width="80">
              <template #default="{ row }"><el-tag size="small" :type="row.active ? 'success' : 'info'">{{ row.active ? '启用' : '停用' }}</el-tag></template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
                <el-button link :type="row.active ? 'warning' : 'success'" @click="toggleActive(row)">
                  {{ row.active ? '停用' : '启用' }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div style="margin-top:12px">
            <el-button type="primary" plain @click="openCreate">新增用户</el-button>
          </div>
        </div>
      </el-col>
      <el-col :span="10">
        <div class="page-card" style="padding:16px;margin-bottom:12px">
          <div class="section-title">运行信息</div>
          <div class="code-block">{{ JSON.stringify(config, null, 2) }}</div>
        </div>
        <div class="page-card" style="padding:16px">
          <div class="section-title">通知渠道</div>
          <div v-for="c in channels" :key="c.id" style="padding:6px 0;border-bottom:1px solid var(--border)">
            {{ c.name }} · {{ c.type }} · {{ c.enabled ? '启用' : '停用' }}
          </div>
          <div v-if="!channels.length" class="empty-hint" style="padding:16px">未配置通知渠道</div>
        </div>
      </el-col>
    </el-row>

    <el-dialog v-model="userVisible" :title="editId ? '编辑用户' : '新增用户'" width="480px">
      <el-form :model="userForm" label-position="top" size="small">
        <el-form-item label="用户名">
          <el-input v-model="userForm.username" :disabled="!!editId" />
        </el-form-item>
        <el-form-item label="姓名"><el-input v-model="userForm.display_name" /></el-form-item>
        <el-form-item :label="editId ? '重置密码（留空则不修改）' : '初始密码'">
          <el-input v-model="userForm.password" placeholder="留空则使用默认密码 ChangeMe@123" show-password />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="userForm.role" style="width:100%">
            <el-option label="观察者（只读）" value="observer" />
            <el-option label="操作员（预演/巡检）" value="operator" />
            <el-option label="管理员（下发/回滚/管理）" value="admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userVisible = false">取消</el-button>
        <el-button type="primary" @click="saveUser">{{ editId ? '保存' : '创建' }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'
const users = ref<any[]>([]); const channels = ref<any[]>([]); const config = ref<any>({})
const userVisible = ref(false)
const editId = ref<number | null>(null)
const userForm = ref({ username: '', display_name: '', password: '', role: 'operator', active: true })
function roleLabel(r: string) { return ({ observer:'观察者', operator:'操作员', admin:'管理员' } as any)[r] || r }
async function load() {
  users.value = await api.get('/api/users').catch(() => [])
  channels.value = await api.get('/api/notify/channels').catch(() => [])
  config.value = await api.get('/api/config').catch(() => ({}))
}
function openEdit(row: any) {
  editId.value = row.id
  userForm.value = { username: row.username, display_name: row.display_name,
                     password: '', role: row.role, active: row.active }
  userVisible.value = true
}
async function toggleActive(row: any) {
  await ElMessageBox.confirm(
    row.active
      ? `停用后 ${row.display_name || row.username} 将立即无法登录（已登录的会话也会被拒绝）。`
      : `确认启用账号 ${row.display_name || row.username}？`,
    row.active ? '停用账号' : '启用账号', { type: 'warning' },
  )
  await api.put(`/api/users/${row.id}`, {
    username: row.username, display_name: row.display_name, role: row.role,
    password: '', active: !row.active, groups: [],
  })
  ElMessage.success('已更新')
  load()
}
async function saveUser() {
  if (!userForm.value.username) { ElMessage.warning('请填写用户名'); return }
  if (editId.value) {
    await api.put(`/api/users/${editId.value}`, userForm.value)
    ElMessage.success('用户已更新')
  } else {
    await api.post('/api/users', userForm.value)
    ElMessage.success('用户已创建')
  }
  userVisible.value = false; editId.value = null; load()
}
function openCreate() {
  editId.value = null
  userForm.value = { username: '', display_name: '', password: '', role: 'operator', active: true }
  userVisible.value = true
}
onMounted(load)
</script>
