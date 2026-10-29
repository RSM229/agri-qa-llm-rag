// 批次5 B5-14/B5-15 的可执行验证（纯 Node，无需浏览器）。
//
// 沿用 tests/stores.cjs 的惯例：ts.transpileModule + new Function 注入 mock，
// 真实执行 DiagnosisView 的 <script setup>，再调用其中的 exportDiagnosis /
// saveToSession，断言：
//   B5-14 导出内容来自服务端已存快照（chatApi.getDiagnosis），不是当前表单；
//         且区分「诊断时间」与「导出时间」、带「审核版本」。
//   B5-15 「保存到对话」不得触发任何新推理（不调 streamChat/startDiagnosis/
//         continueDiagnosis），未完成时不报成功，成功后才提示。
//
// 运行：node tests/diagnosis-actions.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');

const root = path.join(__dirname, '..');
// 允许指向副本，便于做变异测试（把导出改回用表单，本套件必须变红）而不碰源文件
const VIEW = process.env.DIAGNOSIS_VIEW || 'src/views/DiagnosisView.vue';

function ref(value) { return { value }; }
function reactive(target) { return target; }
function computed(getter) {
  return { get value() { return typeof getter === 'function' ? getter() : getter.get(); } };
}

function extractScriptSetup(file) {
  const source = fs.readFileSync(file, 'utf8');
  const open = source.indexOf('<script setup');
  assert.notEqual(open, -1, 'DiagnosisView.vue 必须有 <script setup>');
  const start = source.indexOf('>', open) + 1;
  const end = source.indexOf('</script>', start);
  assert.notEqual(end, -1, '<script setup> 必须闭合');
  return source.slice(start, end);
}

// 服务端已存快照（与「当前表单」故意不同，用于证明导出取的是服务端数据）
const SERVER_SNAPSHOT = {
  id: 'diag-1',
  session_id: 'sess-1',
  crop: '水稻',
  symptoms: ['叶片褐色病斑', '边缘黄化'],
  conditions: '连续阴雨',
  medications: '已用三环唑',
  final_diagnosis: '稻瘟病（服务端结论）',
  treatment_advice: '每亩用三环唑 30g 兑水喷雾（服务端建议）',
  prevention_advice: '合理密植、控氮（服务端预防）',
  confidence: 0.82,
  created_at: '2026-10-28T09:30:00',
  version: 3,
};

function setup({ completed = true } = {}) {
  const calls = [];        // 所有 API / 路由调用
  const messages = [];     // ElMessage 文本
  const downloads = [];    // { name, content }
  const blobs = new Map(); // blob url -> 文本

  const snapshot = completed ? SERVER_SNAPSHOT : { ...SERVER_SNAPSHOT, final_diagnosis: null };

  const chatApi = {
    getDiagnosis: async id => { calls.push(['getDiagnosis', id]); return { ...snapshot, id }; },
    streamChat: async () => { calls.push(['streamChat']); },
    startDiagnosis: async () => { calls.push(['startDiagnosis']); },
    continueDiagnosis: async () => { calls.push(['continueDiagnosis']); },
    askDiagnosis: async () => { calls.push(['askDiagnosis']); },
  };
  const knowledgeApi = new Proxy({}, { get: (_, method) => async () => { calls.push(['knowledgeApi.' + String(method)]); return []; } });
  const chatStore = {
    currentDiagnosis: { ...snapshot },
    selectSession: async id => { calls.push(['selectSession', id]); },
    clearCurrentDiagnosis: () => calls.push(['clearCurrentDiagnosis']),
  };
  const pushed = [];

  const dependencies = name => {
    switch (name) {
      case 'vue': return { ref, reactive, computed, watch: () => {}, onMounted: () => {}, onUnmounted: () => {}, nextTick: async () => {} };
      case 'element-plus': return { ElMessage: {
        success: m => messages.push(['success', m]),
        warning: m => messages.push(['warning', m]),
        error: m => messages.push(['error', m]),
        info: m => messages.push(['info', m]),
      } };
      case '@/stores/chat': return { useChatStore: () => chatStore };
      case '@/api': return { chatApi, knowledgeApi };
      case 'vue-router': return { useRoute: () => ({ params: {}, query: {} }), useRouter: () => ({ push: p => pushed.push(p), replace: p => pushed.push(p) }) };
      case '@/utils/imageCompress': return { compressImage: async f => f };
      case 'dompurify': { const sanitize = html => html; return { default: { sanitize }, sanitize }; }
      case '@element-plus/icons-vue': return new Proxy({}, { get: (_, icon) => ({ name: String(icon) }) });
      default:
        if (String(name).endsWith('.vue')) return { default: { name: String(name) } };
        return require(name);
    }
  };

  // DOM / Blob 桩：捕获下载文件名与真实文本内容
  const URLStub = {
    createObjectURL: blob => { const url = `blob:mock/${blobs.size + 1}`; blobs.set(url, blob); return url; },
    revokeObjectURL: () => {},
  };
  class BlobStub {
    constructor(parts, options) { this.text = (parts || []).join(''); this.options = options || {}; }
  }
  const documentStub = {
    createElement: () => {
      const anchor = {
        download: '', href: '',
        click() {
          const blob = blobs.get(anchor.href);
          downloads.push({ name: anchor.download, content: blob ? blob.text : null, type: blob && blob.options.type });
        },
      };
      return anchor;
    },
    addEventListener: () => {}, removeEventListener: () => {},
  };

  const script = extractScriptSetup(path.join(root, VIEW));
  const js = ts.transpileModule(script, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
  } }).outputText
    // <script setup> 的绑定不导出，这里显式暴露被测函数与内部 form
    + '\n;module.exports.__test__ = { exportDiagnosis, saveToSession, form };\n';

  const module = { exports: {} };
  new Function('require', 'module', 'exports', 'document', 'URL', 'Blob', 'window',
    'FileReader', 'FormData', 'Image', js)(
      dependencies, module, module.exports, documentStub, URLStub, BlobStub, {},
      class { readAsDataURL() { this.onload && this.onload(); } },
      class { append() {} }, class { set src(v) { this.onload && this.onload(); } });

  return { calls, messages, downloads, pushed, chatApi, chatStore, api: module.exports.__test__ };
}

const tests = [];
const test = (name, run) => tests.push({ name, run });

test('B5-14 导出取服务端快照：改过表单也不影响导出内容', async () => {
  const ctx = setup();
  // 用户把表单改成完全不同的作物与症状
  Object.assign(ctx.api.form, { crop: '番茄', symptoms: '表单里被改过的症状',
    conditions: '表单环境', medications: '表单用药' });

  await ctx.api.exportDiagnosis();

  assert.equal(ctx.downloads.length, 1, '应生成一次下载');
  const { name, content } = ctx.downloads[0];
  assert.match(name, /^诊断报告_水稻_/, `文件名须用服务端作物「水稻」，实际 ${name}`);
  assert.ok(content, '必须能取到导出文本');
  // 服务端快照内容必须出现在导出文本中
  for (const expected of ['水稻', '叶片褐色病斑', '稻瘟病（服务端结论）',
                          '每亩用三环唑 30g 兑水喷雾（服务端建议）', '合理密植、控氮（服务端预防）']) {
    assert.ok(content.includes(expected), `导出内容缺少服务端字段「${expected}」`);
  }
  // 表单值绝不能出现（这正是 B5-14 的缺陷特征）
  for (const leaked of ['番茄', '表单里被改过的症状', '表单环境', '表单用药']) {
    assert.ok(!content.includes(leaked), `导出内容泄漏了当前表单值「${leaked}」`);
  }
  assert.equal(ctx.calls[0][0], 'getDiagnosis', '导出前必须先向服务端读取快照');
  assert.equal(ctx.calls[0][1], 'diag-1');
});

test('B5-14 导出区分诊断时间/导出时间并带审核版本', async () => {
  const ctx = setup();
  await ctx.api.exportDiagnosis();
  const content = ctx.downloads[0].content;
  assert.match(content, /诊断时间: /, '须有「诊断时间」');
  assert.match(content, /导出时间: /, '须有「导出时间」');
  assert.match(content, /审核版本: 3/, '须导出服务端审核版本号');
  assert.match(content, /可信度: 82%/, '可信度须按服务端 confidence 计算');
  const diagTime = content.match(/诊断时间: (.+)/)[1];
  const exportTime = content.match(/导出时间: (.+)/)[1];
  assert.notEqual(diagTime, exportTime, '诊断时间与导出时间不得是同一个值（须真正区分）');
  assert.equal(ctx.messages[0][1], '报告已导出');
});

test('B5-14 导出读取失败时不谎报成功', async () => {
  const ctx = setup();
  ctx.calls.length = 0;
  ctx.chatApi.getDiagnosis = async () => { ctx.calls.push(['getDiagnosis']); throw new Error('network'); };
  await ctx.api.exportDiagnosis();
  assert.equal(ctx.downloads.length, 0, '失败时不得产生下载');
  assert.equal(ctx.messages.length, 1);
  assert.equal(ctx.messages[0][0], 'error', '失败必须走 error 提示，不得报成功');
});

test('B5-15 保存到对话不触发任何新推理', async () => {
  const ctx = setup();
  await ctx.api.saveToSession();
  const inference = ctx.calls.filter(c =>
    ['streamChat', 'startDiagnosis', 'continueDiagnosis', 'askDiagnosis'].includes(c[0]));
  assert.deepEqual(inference, [], `保存不得触发推理，实际调用了 ${JSON.stringify(inference)}`);
  assert.deepEqual(ctx.calls.map(c => c[0]), ['getDiagnosis', 'selectSession'],
    '保存只应做「确认服务端状态 + 跳转会话」两步');
  assert.deepEqual(ctx.pushed, ['/'], '保存后应跳回会话页');
  assert.equal(ctx.messages.length, 1);
  assert.equal(ctx.messages[0][0], 'success', '成功后才提示');
  assert.match(ctx.messages[0][1], /已随诊断保存到对话/);
});

test('B5-15 诊断未完成时不得提示成功', async () => {
  const ctx = setup({ completed: false });
  await ctx.api.saveToSession();
  assert.deepEqual(ctx.messages.map(m => m[0]), ['warning'], '未完成只能 warning');
  assert.deepEqual(ctx.pushed, [], '未完成不得跳转');
  assert.deepEqual(ctx.calls.map(c => c[0]), ['getDiagnosis'], '只确认状态，不做后续动作');
});

test('B5-15 保存失败时走 error 提示', async () => {
  const ctx = setup();
  ctx.chatApi.getDiagnosis = async () => { throw new Error('network'); };
  await ctx.api.saveToSession();
  assert.deepEqual(ctx.messages.map(m => m[0]), ['error']);
  assert.deepEqual(ctx.pushed, [], '失败不得跳转');
});

(async () => {
  let failed = 0;
  for (const { name, run } of tests) {
    try { await run(); console.log('PASS  ' + name); }
    catch (error) { failed++; console.log('FAIL  ' + name + '\n      ' + (error.message || error)); }
  }
  console.log(`\n${tests.length - failed}/${tests.length} passed`);
  process.exit(failed ? 1 : 0);
})();
