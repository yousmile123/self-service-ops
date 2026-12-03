<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">审计</div>
        <div class="page-subtitle">谁在什么时候对哪台设备做了什么 · 保留不少于 6 个月</div>
      </div>
    </div>
    <div class="page-card" style="padding:16px">
      <div class="toolbar" style="margin-bottom:12px">
        <el-input v-model="keyword" placeholder="目标 / 详情" clearable style="width:200px" @keyup.enter="load" @clear="load" />
        <el-input v-model="user" placeholder="操作人" clearable style="width:140px" @keyup.enter="load" @clear="load" />
        <el-select v-model="action" placeholder="动作类型" clearable style="width:160px" @change="load">
          <el-option v-for="a in ['login','credential.reveal','template.create','template.update','job.create','job.execute','job.rollback','inspect.run','backup.run','user.create']" :key="a" :label="a" :value="a" />
        </el-select>
        <el-button @click="load" :icon="Search">查询</el-button>
      </div>
      <el-table :data="rows" size="small" style="width:100%">
        <el-table-column prop="id" label="#" width="55" />
        <el-table-column prop="created" label="时间" width="150" />
        <el-table-column prop="user" label="操作人" width="110" />
        <el-table-column prop="action" label="动作" width="150">
          <template #default="{ row }"><code>{{ row.action }}</code></template>
        </el-table-column>
        <el-table-column prop="target" label="对象" width="130" />
        <el-table-column prop="detail" label="详情" min-width="220" />
        <el-table-column prop="ip" label="来源 IP" width="120" />
      </el-table>
      <el-pagination v-model:current-page="page" :page-size="20" :total="total" layout="total, prev, pager, next" @change="load" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { api } from '../api'
const rows = ref<any[]>([]); const total = ref(0); const page = ref(1)
const keyword = ref(''); const user = ref(''); const action = ref('')
async function load() {
  const res = await api.get(`/api/audit-logs?keyword=${encodeURIComponent(keyword.value)}&user=${encodeURIComponent(user.value)}&action=${action.value}&page=${page.value}&size=20`)
  rows.value = res.items; total.value = res.total
}
onMounted(load)
</script>
