import 'element-plus/dist/index.css'
import './style.css'

import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import { installElement } from './plugins/element'
import { router } from './router'

const app = createApp(App)

installElement(app)
app.use(createPinia()).use(router).mount('#app')
