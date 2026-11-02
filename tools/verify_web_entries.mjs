import { spawn } from 'node:child_process'
import { mkdir, rm } from 'node:fs/promises'
import { resolve } from 'node:path'

const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const port = 9224
const outDir = resolve('project_plan_assets')
const token = process.argv[2]
if (!token) throw new Error('usage: node tools/verify_web_entries.mjs <token>')
const profile = resolve(outDir, `verify-profile-${Date.now()}`)
await mkdir(outDir, { recursive: true })
const child = spawn(chrome, ['--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run', '--remote-debugging-address=127.0.0.1', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, '--window-size=1440,1000', 'http://127.0.0.1:5173/login'], { stdio: 'ignore' })
const sleep = ms => new Promise(r => setTimeout(r, ms))
let page
for (let i = 0; i < 30; i++) { try { const pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); page = pages.find(x => x.type === 'page'); if (page) break } catch {} await sleep(300) }
if (!page) throw new Error('Chrome page unavailable')
let seq = 0; const pending = new Map(); const ws = new WebSocket(page.webSocketDebuggerUrl)
ws.addEventListener('message', e => { const msg = JSON.parse(e.data); if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id) } })
await new Promise((resolve, reject) => { ws.addEventListener('open', resolve, { once: true }); ws.addEventListener('error', reject, { once: true }) })
const call = (method, params = {}) => new Promise((resolve, reject) => { const id = ++seq; pending.set(id, msg => msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result)); ws.send(JSON.stringify({ id, method, params })) })
await call('Runtime.enable')
await call('Runtime.evaluate', { expression: `localStorage.setItem('token', ${JSON.stringify(token)}); location.href='/'` })
await sleep(3000)

const checks = [
  ['问答首页', '/', ['AI赋农', '拍照', '诊断', '发送']],
  ['智能问诊', '/diagnosis', ['智能病虫害诊断', '作物', '症状描述', '上传图片', '开始诊断']],
  ['农业知识库', '/knowledge', ['农业知识库', '关键词', '搜索']],
  ['典型案例库', '/cases', ['典型案例库', '专家已审核']],
  ['历史记录', '/history', ['历史记录', '对话记录', '诊断记录']],
  ['我的收藏', '/favorites', ['我的收藏', '全部', '回答', '知识', '诊断']],
  ['我的反馈', '/feedback', ['我的反馈', '评分', '处理状态']],
  ['通知提醒', '/notifications', ['通知与农事提醒', '新增提醒']],
  ['个人设置', '/settings', ['个人设置', '个人资料', '对话设置', '安全设置']],
  ['隐私说明', '/privacy', ['隐私政策与使用说明', '数据用途', 'AI 使用边界']],
]
const results = []
for (const [name, route, required] of checks) {
  await call('Page.navigate', { url: `http://127.0.0.1:5173${route}` }); await sleep(1800)
  const state = await call('Runtime.evaluate', { expression: '({url:location.href,text:document.body.innerText})', returnByValue: true })
  const { url, text } = state.result.value
  const missing = required.filter(x => !text.includes(x))
  results.push({ name, route, url, status: missing.length ? '异常' : '正常', missing })
}
await call('Page.navigate', { url: 'http://127.0.0.1:5173/knowledge/03a501d5-9871-4ffa-a7ef-303ccd9986ec' }); await sleep(3000)
const knowledgeClick = await call('Runtime.evaluate', { expression: `document.body.innerText.includes('收藏知识')`, returnByValue: true })
await sleep(1200)
const detailState = await call('Runtime.evaluate', { expression: '({url:location.href,text:document.body.innerText.slice(0,500)})', returnByValue: true })
results.push({ name: '知识库详情入口', route: '/knowledge/:id', status: knowledgeClick.result.value && detailState.result.value.url.includes('/knowledge/') ? '正常' : '异常', url: detailState.result.value.url })
await call('Page.navigate', { url: 'http://127.0.0.1:5173/cases' }); await sleep(3000)
const caseClick = await call('Runtime.evaluate', { expression: `(() => { const el=document.querySelector('.case'); if (!el) return false; el.click(); return true })()`, returnByValue: true })
await sleep(800)
const caseState = await call('Runtime.evaluate', { expression: 'document.body.innerText.includes("案例详情")', returnByValue: true })
results.push({ name: '案例详情点击', route: '/cases', status: caseClick.result.value && caseState.result.value ? '正常' : '未发现可点击案例', url: 'http://127.0.0.1:5173/cases' })
for (const route of ['/expert', '/admin']) {
  await call('Page.navigate', { url: `http://127.0.0.1:5173${route}` }); await sleep(1800)
  const protectedState = await call('Runtime.evaluate', { expression: '({url:location.href,text:document.body.innerText})', returnByValue: true })
  results.push({ name: `${route} 权限入口`, route, status: protectedState.result.value.url.endsWith('/') ? '正常（按权限拦截）' : '异常', url: protectedState.result.value.url })
}
console.log(JSON.stringify(results, null, 2))
ws.close(); child.kill()
