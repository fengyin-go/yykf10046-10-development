import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import PredictionDetailView from '@/views/PredictionDetailView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/prediction-detail/:predId', name: 'prediction-detail', component: PredictionDetailView, props: true },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
