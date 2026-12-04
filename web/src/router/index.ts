import { createRouter, createWebHashHistory, RouteRecordRaw } from 'vue-router'
import { getToken } from '../api'

const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('../pages/Login.vue') },
  {
    path: '/',
    component: () => import('../layout/MainLayout.vue'),
    redirect: '/dashboard',
    children: [
      { path: 'dashboard', name: 'dashboard', component: () => import('../pages/Dashboard.vue') },
      { path: 'assets', name: 'assets', component: () => import('../pages/Assets.vue') },
      { path: 'credentials', name: 'credentials', component: () => import('../pages/Credentials.vue') },
      { path: 'templates', name: 'templates', component: () => import('../pages/Templates.vue') },
      { path: 'deploy', name: 'deploy', component: () => import('../pages/Deploy.vue') },
      { path: 'deploy/wizard', name: 'deploy-wizard', component: () => import('../pages/DeployWizard.vue') },
      { path: 'inspect', name: 'inspect', component: () => import('../pages/Inspect.vue') },
      { path: 'compliance', name: 'compliance', component: () => import('../pages/Compliance.vue') },
      { path: 'backup', name: 'backup', component: () => import('../pages/Backup.vue') },
      { path: 'ztp', name: 'ztp', component: () => import('../pages/Ztp.vue') },
      { path: 'topo', name: 'topo', component: () => import('../pages/Topo.vue') },
      { path: 'audit', name: 'audit', component: () => import('../pages/Audit.vue') },
      { path: 'system', name: 'system', component: () => import('../pages/System.vue') },
      { path: 'help', name: 'help', component: () => import('../pages/Help.vue') },
    ],
  },
]

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.beforeEach((to, _from, next) => {
  if (to.name !== 'login' && !getToken()) {
    next({ name: 'login' })
  } else if (to.name === 'login' && getToken()) {
    next({ name: 'dashboard' })
  } else {
    next()
  }
})
