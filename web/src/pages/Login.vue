<template>
  <div class="login-page">
    <div class="login-box">
      <h1>自助运维平台</h1>
      <div class="sub">面向网络设备的变更与巡检操作台</div>
      <el-form @submit.prevent="doLogin" label-position="top">
        <el-form-item label="用户名">
          <el-input v-model="username" size="large" placeholder="请输入用户名" :prefix-icon="User" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="password" type="password" size="large" placeholder="请输入密码"
                    :prefix-icon="Lock" show-password @keyup.enter="doLogin" />
        </el-form-item>
        <el-button type="primary" size="large" style="width:100%" :loading="loading" @click="doLogin">
          登录
        </el-button>
      </el-form>
      <div style="margin-top:16px;font-size:11px;color:#9CA3AF;text-align:center">
        演示账号：admin / Admin@123456
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { User, Lock } from '@element-plus/icons-vue'
import { useAppStore } from '../store'

const store = useAppStore()
const router = useRouter()
const username = ref('admin')
const password = ref('Admin@123456')
const loading = ref(false)

async function doLogin() {
  loading.value = true
  try {
    await store.login(username.value, password.value)
    router.push('/dashboard')
  } finally {
    loading.value = false
  }
}
</script>
