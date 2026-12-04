<template>
  <div class="app-shell">
    <!-- 左侧 64px 图标导航 -->
    <aside class="sidebar">
      <div class="sidebar-logo"><span class="logo-mark">◆</span><span class="logo-text">自助运维助手</span></div>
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
        <span class="help-trigger" title="帮助中心 · 操作手册" @click="helpVisible = true">
          <el-icon><QuestionFilled /></el-icon>帮助
        </span>
        <el-dropdown trigger="click" @command="onThemeChange">
          <span class="theme-trigger" title="切换主题皮肤">
            <span class="theme-swatch" :style="{ background: currentTheme.swatch }"></span>
            {{ currentTheme.name }}<el-icon><ArrowDown /></el-icon>
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-for="t in THEMES" :key="t.key" :command="t.key"
                                :disabled="t.key === currentTheme.key">
                <span class="theme-swatch sm" :style="{ background: t.swatch }"></span>
                <span class="theme-name">{{ t.name }}</span>
                <span class="theme-desc">{{ t.desc }}</span>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-dropdown>
          <span style="cursor:pointer;display:flex;align-items:center;gap:6px">
            <el-icon><User /></el-icon>{{ store.displayName }}<el-icon><ArrowDown /></el-icon>
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item disabled>角色：{{ roleLabel }}</el-dropdown-item>
              <el-dropdown-item divided @click="$router.push('/help')">帮助中心（独立页）</el-dropdown-item>
              <el-dropdown-item @click="logout">退出登录</el-dropdown-item>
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

    <!-- 帮助中心：右上角“帮助”入口，全屏内嵌 Web CHM 手册 -->
    <HelpCenter v-model="helpVisible" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '../store'
import { api } from '../api'
import { User, ArrowDown, SwitchButton, QuestionFilled } from '@element-plus/icons-vue'
import { THEMES, currentTheme, applyTheme } from '../theme'
import HelpCenter from '../components/HelpCenter.vue'

const store = useAppStore()
const helpVisible = ref(false)
const route = useRoute()
const router = useRouter()
const runningJobs = ref(0)
let timer: number | undefined

const ROLE_LEVEL: Record<string, number> = { observer: 0, operator: 1, admin: 2 }

/** 菜单按角色过滤：观察者不该看到「系统设置/凭证管理」再撞 403。 */
const sortedCaps = computed(() => {
  const mine = ROLE_LEVEL[store.role] ?? 0
  return [...store.capabilities]
    .filter((c: any) => mine >= (ROLE_LEVEL[c.min_role || 'observer'] ?? 0))
    .sort((a, b) => a.order - b.order)
})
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
function onThemeChange(key: string) {
  const t = THEMES.find((x) => x.key === key)
  if (t) applyTheme(t)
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

<style scoped>
.help-trigger {
  cursor: pointer; display: flex; align-items: center; gap: 5px;
  font-size: 12px; color: var(--text-sub); padding: 6px 9px; border-radius: 3px;
  white-space: nowrap;
}
.help-trigger:hover { background: var(--card-bg); color: var(--primary); }
.theme-trigger {
  cursor: pointer; display: flex; align-items: center; gap: 6px;
  font-size: 12px; color: var(--text-sub); padding: 6px 8px; border-radius: 3px;
}
.theme-trigger:hover { background: var(--card-bg); color: var(--primary); }
.theme-swatch {
  width: 14px; height: 14px; border-radius: 50%; display: inline-block;
  border: 2px solid var(--bg); box-shadow: 0 0 0 1px var(--border); flex-shrink: 0;
}
.theme-swatch.sm { width: 12px; height: 12px; margin-right: 8px; }
.theme-name { font-size: 12px; color: var(--text); }
.theme-desc { font-size: 11px; color: var(--text-sub); margin-left: auto; padding-left: 16px; }
</style>
