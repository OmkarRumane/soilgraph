import { createRouter, createWebHashHistory } from 'vue-router'
import HelpView from './views/HelpView.vue'
import HomeView from './views/HomeView.vue'
import NewPlanView from './views/NewPlanView.vue'
import PlanDetailView from './views/PlanDetailView.vue'
import PlansView from './views/PlansView.vue'

export default createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', component: HomeView },
    { path: '/new', component: NewPlanView },
    { path: '/plans', component: PlansView },
    { path: '/plans/:id', component: PlanDetailView, props: true },
    { path: '/help', component: HelpView },
    { path: '/:rest(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
