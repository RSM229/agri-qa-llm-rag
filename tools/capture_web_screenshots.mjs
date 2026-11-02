import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'

const chrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const port = 9223
const outDir = resolve(process.argv[2])
const token = process.argv[3]
if (!outDir || !token) throw new Error('usage: node tools/capture_web_screenshots.mjs <outdir> <token>')

await mkdir(outDir, { recursive: true })
const profile = resolve(outDir, `chrome-profile-${Date.now()}`)
const child = spawn(chrome, [
  '--headless=new', '--disable-gpu', '--no-sandbox', '--no-first-run', '--hide-scrollbars',
  `--remote-debugging-address=127.0.0.1`,
  `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  '--window-size=1440,1000', 'http://127.0.0.1:5173/login',
], { stdio: 'ignore' })

const sleep = ms => new Promise(r => setTimeout(r, ms))
let page
for (let i = 0; i < 30; i++) {
  try {
    const pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json()
    page = pages.find(x => x.type === 'page')
    if (page) break
  } catch {}
  await sleep(300)
}
if (!page) throw new Error('Chrome DevTools page unavailable')

let seq = 0
const pending = new Map()
const ws = new WebSocket(page.webSocketDebuggerUrl)
ws.addEventListener('message', event => {
  const msg = JSON.parse(event.data)
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg)
    pending.delete(msg.id)
  }
})
await new Promise((resolve, reject) => {
  ws.addEventListener('open', resolve, { once: true })
  ws.addEventListener('error', reject, { once: true })
})
const call = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++seq
  pending.set(id, msg => msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result))
  ws.send(JSON.stringify({ id, method, params }))
})

await call('Page.enable')
await call('Runtime.enable')
await call('DOM.enable')
await call('Runtime.evaluate', { expression: `localStorage.setItem('token', ${JSON.stringify(token)}); location.href='/';` })
await sleep(3500)

for (const [name, route, wait = 3200] of [
  ['web_chat.png', '/', 7000],
  ['web_diagnosis.png', '/diagnosis'],
  ['web_knowledge.png', '/knowledge'],
  ['web_cases.png', '/cases'],
  ['web_history.png', '/history'],
  ['web_favorites.png', '/favorites'],
  ['web_feedback.png', '/feedback'],
  ['web_settings.png', '/settings'],
  ['web_notifications.png', '/notifications'],
  ['web_privacy.png', '/privacy'],
]) {
  await call('Page.navigate', { url: `http://127.0.0.1:5173${route}` })
  await sleep(wait)
  const state = await call('Runtime.evaluate', { expression: 'location.href + " | " + document.body.innerText.slice(0, 80)', returnByValue: true })
  console.log(`[page] ${state.result.value}`)
  const shot = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile(`${outDir}/${name}`, Buffer.from(shot.data, 'base64'))
  console.log(`[done] ${name}`)
}

// 上传一张项目内的农业图片，验证“拍照/上传图片→识别结果”链路。
await call('Page.navigate', { url: 'http://127.0.0.1:5173/' })
await sleep(5000)
const documentNode = await call('DOM.getDocument', { depth: -1 })
const inputNode = await call('DOM.querySelector', {
  nodeId: documentNode.root.nodeId,
  selector: '.hidden-input',
})
if (inputNode.nodeId) {
  await call('DOM.setFileInputFiles', {
    nodeId: inputNode.nodeId,
    files: [resolve(process.cwd(), 'agri-wiki/raw/科研院所/中国农科院植保所/推广成果/农药新剂型及生物肥/农药新剂型噻虫胺包埋颗粒剂_img1.jpg')],
  })
  await sleep(2500)
  await call('Runtime.evaluate', {
    expression: `(() => { const btn = document.querySelector('.send-btn'); if (btn) btn.click(); return Boolean(btn) })()`,
    returnByValue: true,
  })
  await sleep(20000)
  const imageShot = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await writeFile(`${outDir}/web_image_recognition.png`, Buffer.from(imageShot.data, 'base64'))
  console.log('[done] web_image_recognition.png')
}

// 额外拍摄一次真实问答后的结果页，验证输入、请求和回答展示链路。
await call('Page.navigate', { url: 'http://127.0.0.1:5173/' })
await sleep(4500)
await call('Runtime.evaluate', {
  expression: `(() => { const el = document.querySelector('.question-tag'); if (el) el.click(); return Boolean(el) })()`,
  returnByValue: true,
})
await sleep(15000)
// 流式回答落库后重新加载页面，验证历史消息能够正常回显。
await call('Page.navigate', { url: 'http://127.0.0.1:5173/history' })
await sleep(2200)
await call('Page.navigate', { url: 'http://127.0.0.1:5173/' })
await sleep(4500)
const answerShot = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
await writeFile(`${outDir}/web_chat_answer.png`, Buffer.from(answerShot.data, 'base64'))
console.log('[done] web_chat_answer.png')

ws.close()
child.kill()
