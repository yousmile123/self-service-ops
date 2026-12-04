<template>
  <el-dialog
    :model-value="modelValue"
    @update:model-value="$emit('update:modelValue', $event)"
    fullscreen
    :show-close="false"
    class="help-dialog"
    destroy-on-close
  >
    <template #header>
      <div class="help-head">
        <div class="help-brand">
          <el-icon><QuestionFilled /></el-icon>
          <span class="help-title">帮助中心 · 操作手册</span>
          <span class="help-tag">Web CHM</span>
        </div>
        <div class="help-actions">
          <el-button size="small" :icon="Download" :loading="downloading === 'webchm'" @click="download('webchm')">下载 Web 版</el-button>
          <el-button size="small" :icon="Download" :loading="downloading === 'pdf'" @click="download('pdf')">下载 PDF</el-button>
          <el-button size="small" :icon="Download" :loading="downloading === 'chm'" @click="download('chm')">下载 CHM</el-button>
          <el-button size="small" type="primary" plain :icon="Download" :loading="downloading === 'ztp-guide'" @click="download('ztp-guide')">零配开局指南</el-button>
          <el-button size="small" :icon="Monitor" @click="openNew">新窗口打开</el-button>
          <el-button size="small" :icon="Close" @click="$emit('update:modelValue', false)">关闭</el-button>
        </div>
      </div>
    </template>
    <div class="help-body">
      <iframe
        ref="frame"
        :src="helpUrl"
        title="操作手册"
        frameborder="0"
        allow="fullscreen"
        @load="onFrameLoad"
      ></iframe>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { QuestionFilled, Download, Monitor, Close } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { currentTheme } from '../theme'

defineProps<{ modelValue: boolean }>()
defineEmits(['update:modelValue'])

const frame = ref<HTMLIFrameElement | null>(null)
const downloading = ref('')
const helpUrl = computed(() => `${location.origin}/help/index.html`)

// 平台主题同步到 Web CHM（其 data-theme 支持 ocean 视为默认）
function onFrameLoad() {
  const key = currentTheme.value.key
  const theme = key === 'ocean' || key === 'violet' ? '' : key
  try {
    frame.value?.contentWindow?.postMessage({ type: 'help-theme', theme }, location.origin)
  } catch { /* 跨域时忽略 */ }
}

function openNew() {
  window.open(helpUrl.value, '_blank')
}

async function download(key: string) {
  if (downloading.value) return
  downloading.value = key
  try {
    await api.download(`/api/help/download/${key}`)
    ElMessage.success('已开始下载')
  } catch {
    // api.download 已提示具体错误
  } finally {
    downloading.value = ''
  }
}
</script>

<style scoped>
.help-head {
  display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
}
.help-brand { display: flex; align-items: center; gap: 8px; }
.help-brand .el-icon { font-size: 18px; color: var(--primary); }
.help-title { font-size: 15px; font-weight: 600; }
.help-tag {
  font-size: 10px; color: var(--primary); border: 1px solid var(--primary);
  border-radius: 9px; padding: 1px 7px;
}
.help-actions { display: flex; gap: 6px; flex-wrap: wrap; }
.help-body { height: calc(100vh - 90px); margin: -12px -4px -4px; }
.help-body iframe { width: 100%; height: 100%; border: 0; display: block; background: var(--bg); }
</style>

<style>
.help-dialog .el-dialog__header { padding: 12px 18px; margin: 0; border-bottom: 1px solid var(--border); }
.help-dialog .el-dialog__body { padding: 12px 8px 8px; height: calc(100vh - 56px); }
</style>
