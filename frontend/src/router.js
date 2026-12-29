import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from './api'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('./views/Login.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    path: '/',
    component: () => import('./views/Layout.vue'),
    children: [
      { path: '', name: 'dashboard', component: () => import('./views/Dashboard.vue'), meta: { title: '集群总览' } },
      { path: 'calendar', name: 'calendar', component: () => import('./views/Calendar.vue'), meta: { title: '显卡日历' } },
      { path: 'processes', name: 'processes', component: () => import('./views/Processes.vue'), meta: { title: '任务与算力榜' } },
      { path: 'compare', name: 'compare', component: () => import('./views/Compare.vue'), meta: { title: '自由监控对比' } },
      { path: 'health', name: 'health', component: () => import('./views/HealthCheck.vue'), meta: { title: '硬件体检中心' } },
      { path: 'storage', name: 'storage', component: () => import('./views/StorageGov.vue'), meta: { title: '磁盘空间治理' } },
      { path: 'agent', name: 'agent', component: () => import('./views/AgentHub.vue'), meta: { title: 'Agent 接入中心' } },
      { path: 'host/:id', name: 'host', component: () => import('./views/HostDetail.vue'), meta: { title: '节点详情' } },
      { path: 'host/:id/terminal', name: 'terminal', component: () => import('./views/TerminalView.vue'), meta: { title: 'Web 终端 & tmux' } },
      { path: 'host/:id/files', name: 'files', component: () => import('./views/Files.vue'), meta: { title: '文件与日志工作台' } },
      { path: 'credentials', name: 'credentials', component: () => import('./views/Credentials.vue'), meta: { title: '我的凭据' } },
      { path: 'admin', name: 'admin', component: () => import('./views/Admin.vue'), meta: { title: '系统管理' } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to) => {
  if (!to.meta.public && !getToken()) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path === '/login' && getToken()) {
    return { path: '/' }
  }
  return true
})

export default router
