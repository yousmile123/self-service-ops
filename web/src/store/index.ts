/** Pinia 全局状态：用户信息、能力菜单、驱动模式。 */
import { defineStore } from 'pinia'
import { api, getToken, setToken, clearToken } from '../api'

export interface Capability {
  key: string
  name: string
  icon: string
  route: string
  perm: string
  order: number
}

export const useAppStore = defineStore('app', {
  state: () => ({
    token: getToken(),
    username: '',
    displayName: '',
    role: '',
    capabilities: [] as Capability[],
    driverMode: 'mock',
    appVersion: '',
    collapsed: false,
  }),
  getters: {
    isAdmin: (s) => s.role === 'admin',
    canOperate: (s) => ['operator', 'admin'].includes(s.role),
  },
  actions: {
    async bootstrap() {
      const cfg = await api.get('/api/config').catch(() => null)
      if (cfg) {
        this.driverMode = cfg.driver_mode
        this.appVersion = cfg.version
      }
      if (this.token) {
        const me = await api.get('/api/auth/me').catch(() => null)
        if (me) {
          this.username = me.username
          this.displayName = me.display_name || me.username
          this.role = me.role
          const caps = await api.get('/api/registry').catch(() => [])
          this.capabilities = caps
        } else {
          this.logout()
        }
      }
    },
    async login(username: string, password: string) {
      const data = await api.post('/api/auth/login', { username, password })
      // 关键：必须持久化到 localStorage，后续所有请求都从那里读 token
      setToken(data.token)
      this.token = data.token
      this.username = data.username
      this.displayName = data.display_name || data.username
      this.role = data.role
      const caps = await api.get('/api/registry').catch(() => [])
      this.capabilities = caps
    },
    logout() {
      clearToken()
      this.token = ''
      this.username = ''
      this.displayName = ''
      this.role = ''
      this.capabilities = []
    },
  },
})
