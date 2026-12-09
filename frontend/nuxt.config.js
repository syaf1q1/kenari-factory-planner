export default defineNuxtConfig({
  ssr: false,
  telemetry: false,
  devtools: { enabled: false },
  css: ['~/assets/planner.css'],
  app: {
    baseURL: '/workspace/',
    head: {
      title: 'Operations planner · Kenari Electronics',
      meta: [{ name: 'description', content: 'Daily production and material planning' }],
      link: [{ rel: 'stylesheet', href: '/static/brand.css' }],
    },
  },
})
