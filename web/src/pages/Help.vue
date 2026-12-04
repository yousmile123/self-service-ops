<template>
  <div class="help-page">
    <div class="page-head">
      <div>
        <div class="page-title">帮助中心 · 操作手册</div>
        <div class="page-subtitle">Web CHM 单文件手册：目录树 / 全文搜索 / 主题切换 / 打印</div>
      </div>
      <div class="help-tools">
        <el-button size="small" :icon="Download" :loading="downloading === 'webchm'" @click="download('webchm')">Web 版</el-button>
        <el-button size="small" :icon="Download" :loading="downloading === 'pdf'" @click="download('pdf')">PDF</el-button>
        <el-button size="small" :icon="Download" :loading="downloading === 'chm'" @click="download('chm')">CHM</el-button>
        <el-button size="small" type="primary" plain :icon="Download" :loading="downloading === 'ztp-guide'" @click="download('ztp-guide')">零配开局指南</el-button>
        <el-button size="small" :icon="Monitor" @click="openNew">新窗口</el-button>
      </div>
    </div>
    <div class="page-card help-frame-card">
      <iframe :src="helpUrl" title="操作手册" frameborder="0" @load="onFrameLoad"></iframe>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { Download, Monitor } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { currentTheme } from '../theme'

const frame = ref<HTMLIFrameElement | null>(null)
const downloading = ref('')
const helpUrl = computed(() => `${location.origin}/help/index.html`)

function onFrameLoad() {
  const key = currentTheme.value.key
  const theme = key === 'ocean' || key === 'violet' ? '' : key
  try {
    frame.value?.contentWindow?.postMessage({ type: 'help-theme', theme }, location.origin)
  } catch { /* ignore */ }
}
function openNew() { window.open(helpUrl.value, '_blank') }
async function download(key: string) {
  if (downloading.value) return
  downloading.value = key
  try {
    await api.download(`/api/help/download/${key}`)
    ElMessage.success('已开始下载')
  } catch { /* api 已提示 */ } finally { downloading.value = '' }
}
onMounted(() => { /* iframe 加载后由 load 事件同步主题 */ })
</script>

<style scoped>
.help-tools { display: flex; gap: 6px; }
.help-frame-card { overflow: hidden; height: calc(100vh - 150px); min-height: 520px; }
.help-frame-card iframe { width: 100%; height: 100%; border: 0; display: block; }
</style>
