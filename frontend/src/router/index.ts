import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import TeacherPublicView from '@/views/TeacherPublicView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/teacher-public', name: 'teacher-public', component: TeacherPublicView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
