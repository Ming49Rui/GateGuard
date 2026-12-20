import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHashHistory } from 'vue-router'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './console.css'
import './style.css'
import App from './App.vue'
import Home from './Home.vue'
import Runs from './Runs.vue'
import Experiment from './Experiment.vue'
import Admin from './Admin.vue'

document.documentElement.classList.add('dark')
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    {path:'/', component: Home},
    {path:'/experiment/:id?', component: Experiment},
    {path:'/standards',component:()=>import('./Standards.vue')},
    {path:'/history', component: Runs},
    {path:'/evaluation', component:()=>import('./Evaluation.vue')},
    {path:'/drill', component: () => import('./Drill.vue')},
    {path:'/review', component: Runs},
    {path:'/users', component: Admin},
    {path:'/audit', component: Admin},
    {path:'/:pathMatch(.*)*', redirect:'/'},
  ],
  scrollBehavior: () => ({top:0}),
})
createApp(App).use(createPinia()).use(router).mount('#app')
