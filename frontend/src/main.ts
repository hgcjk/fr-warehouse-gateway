import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import './styles/theme.css'
import './style.css'

import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import { initTheme } from './composables/useTheme'
import { installElement } from './plugins/element'
import { router } from './router'

initTheme()

const app = createApp(App)

installElement(app)
app.use(createPinia()).use(router).mount('#app')
