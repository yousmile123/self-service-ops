<template>
  <div class="app-shell">
    <!-- 左侧 64px 图标导航 -->
    <aside class="sidebar">
      <div class="sidebar-logo"><span class="logo-mark">◆</span><span class="logo-text">自助运维平台</span></div>
      <div
        v-for="cap in sortedCaps"
        :key="cap.key"
        class="nav-item"
        :class="{ active: isActive(cap) }"
        @click="$router.push(cap.route)"
      >
        <el-icon class="icon"><component :is="cap.icon" /></el-icon>
        <span class="label">{{ cap.name }}</span>
      </div>
      <div class="nav-spacer"></div>
      <div class="nav-item" @click="logout">
        <el-icon class="icon"><SwitchButton /></el-icon>
        <span class="label">退出登录</span>
      </div>
    </aside>

    <div class="main-area">
      <!-- 顶栏 56px -->
      <header class="topbar">
        <span class="product-name">控制台</span>
        <span class="crumb">/ {{ currentName }}</span>
        <span class="spacer"></span>
        <span class="env-badge" :class="{ prod: store.driverMode === 'ssh' }">
          {{ store.driverMode === 'mock' ? '演示模式 · 模拟设备' : '生产模式 · 真实设备' }}
        </span>
        <el-dropdown>
          <span style="cursor:pointer;display:flex;align-items:center;gap:6px">
            <el-icon><User /></el-icon>{{ store.displayName }}<el-icon><ArrowDown /></el-icon>
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item disabled>角色：{{ roleLabel }}</el-dropdown-item>
              <el-dropdown-item divided @click="logout">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </header>

      <!-- 内容区 -->
      <main class="content">
        <router-view />
      </main>

      <!-- 底部状态条 28px -->
      <footer class="statusbar">
        <span><i class="status-dot" :class="runningJobs ? 'busy' : 'online'"></i>{{ runningJobs ? `${runningJobs} 个作业运行中` : '系统就绪' }}</span>
        <span>驱动：{{ store.driverMode === 'mock' ? 'Mock 模拟' : 'SSH CLI' }}</span>
        <span class="spacer" style="flex:1"></span>
        <span>v{{ store.appVersion || '0.1.0' }}</span>
      </footer>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '../store'
import { api } from '../api'
import { User, ArrowDown, SwitchButton } from '@element-plus/icons-vue'

const store = useAppStore()
const route = useRoute()
const router = useRouter()
const runningJobs = ref(0)
let timer: number | undefined

const sortedCaps = computed(() => [...store.capabilities].sort((a, b) => a.order - b.order))
const currentName = computed(() => {
  const cap = store.capabilities.find((c) => route.path.startsWith(c.route))
  return cap?.name || '控制台'
})
const roleLabel = computed(() => ({ observer: '观察者', operator: '操作员', admin: '管理员' }[store.role] || store.role))

function isActive(cap: any) {
  return route.path === cap.route || route.path.startsWith(cap.route + '/')
}
function logout() {
  store.logout()
  router.push('/login')
}
async function pollJobs() {
  try {
    const res = await api.get('/api/jobs?status=running&size=1')
    runningJobs.value = res.total || 0
  } catch { /* ignore */ }
}
onMounted(() => {
  pollJobs()
  timer = window.setInterval(pollJobs, 5000)
})
onUnmounted(() => { if (timer) clearInterval(timer) })
</script>
