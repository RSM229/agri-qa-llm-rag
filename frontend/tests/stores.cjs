const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const { createPinia, setActivePinia } = require('pinia');
const root = path.join(__dirname, '..');
function deferred() {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return { promise, resolve };
}
function setup() {
  setActivePinia(createPinia());
  const saved = new Map();
  const localStorage = { getItem: key => saved.get(key) || null,
    setItem: (key, value) => saved.set(key, value), removeItem: key => saved.delete(key) };
  let identity = 'A', authModule;
  const api = {
    authApi: {
      logout: async () => ({}),
      login: async username => { identity = username; return { access_token: 'token-' + username }; },
      getMe: async () => ({ id: identity, username: identity }),
      getSettings: async () => ({ settings: identity === 'A' ? { model: 'A-model' } : {} }),
      updateProfile: async data => data,
      updateSettings: async () => ({}),
    },
    sessionApi: {
      list: async () => [{ id: 'session-' + identity }],
      getMessages: async () => [{ id: 'message', content: identity + '-PRIVATE', images: [] }],
      create: async () => ({ id: 'new-session' }),
    },
    chatApi: {
      streamChat: async function* () { yield { type: 'message', content: 'answer' }; yield { type: 'done', message_id: 'saved-id' }; },
      startDiagnosis: async () => ({ id: 'diagnosis' }),
    },
  };
  function load(relative) {
    const source = fs.readFileSync(path.join(root, relative), 'utf8');
    const js = ts.transpileModule(source, { compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
    }}).outputText;
    const module = { exports: {} };
    const dependencies = name => name === '@/api' ? api : name === '@/stores/auth' ? authModule : name === 'element-plus' ? { ElMessage: { warning() {} } } : require(name);
    new Function('require', 'module', 'exports', 'localStorage', js)(dependencies, module, module.exports, localStorage);
    return module.exports;
  }
  authModule = load('src/stores/auth.ts');
  const { useChatStore } = load('src/stores/chat.ts');
  return { auth: authModule.useAuthStore(), chat: useChatStore(), api, saved };
}
const tests = [];
function test(name, run) { tests.push({ name, run }); }
function loadApi(request, fetch) {
  const js = ts.transpileModule(fs.readFileSync(path.join(root, 'src/api/index.ts'), 'utf8')
    .replaceAll('import.meta.env', '({})'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const module = { exports: {} };
  new Function('require', 'module', 'exports', 'localStorage', 'fetch', js)(
    name => name === '@/stores/auth' ? { useAuthStore: () => ({ token: 'test-token' }) } : ({ default: request, assertSecureTransport() {}, handleUnauthorized() {} }), module, module.exports, { getItem: () => 'test-token' }, fetch);
  return module.exports;
}
test('account switch clears messages, diagnosis, selection and preferences', async () => {
  const { auth, chat } = setup();
  await auth.login('A', 'test'); await chat.loadSessions();
  chat.currentDiagnosis = { id: 'A-private' };
  auth.logout();
  assert.deepEqual(chat.messages, {});
  assert.equal(chat.currentDiagnosis, null);
  assert.equal(chat.currentSessionId, null);
  await auth.login('B', 'test'); await chat.loadSessions();
  assert.equal(chat.currentSessionId, 'session-B');
  assert.equal(chat.currentMessages[0].content, 'B-PRIVATE');
  assert.equal(auth.settings.model, 'qwen2.5:latest');
});
test('late history response cannot repopulate a new account cache', async () => {
  const { auth, chat, api } = setup(); await auth.login('A', 'test');
  const pending = deferred(); api.sessionApi.getMessages = () => pending.promise;
  const request = chat.loadMessages('session-A'); auth.logout(); await auth.login('B', 'test');
  pending.resolve([{ content: 'A-private' }]); await request;
  assert.deepEqual(chat.messages, {});
});
test('late diagnosis and settings responses cannot overwrite new identity', async () => {
  const { auth, chat, api } = setup(); await auth.login('A', 'test');
  const pending = deferred(), settings = deferred();
  api.chatApi.startDiagnosis = () => pending.promise;
  api.authApi.updateSettings = () => settings.promise;
  const first = chat.startDiagnosis({ session_id: 'A', crop: 'rice', symptoms: 'spots' });
  const second = auth.saveSettings({ model: 'A-late' });
  auth.logout(); await auth.login('B', 'test');
  const rejected = assert.rejects(first, { name: 'AbortError' });
  pending.resolve({ id: 'A-private' }); settings.resolve({}); await Promise.all([rejected, second]);
  assert.equal(chat.currentDiagnosis, null); assert.equal(auth.settings.model, 'qwen2.5:latest');
});
test('switch aborts old stream and ignores its delayed chunks', async () => {
  const { auth, chat, api } = setup(); await auth.login('A', 'test');
  const pending = deferred(); let signal;
  api.chatApi.streamChat = async function* (_, supplied) {
    signal = supplied; await pending.promise; yield { type: 'message', content: 'A-private' };
  };
  const request = chat.sendMessageStream('A', 'question');
  auth.logout(); await auth.login('B', 'test');
  assert.equal(signal.aborted, true);
  pending.resolve(); await request;
  assert.deepEqual(chat.messages, {}); assert.equal(chat.isTyping, false);
});
test('refreshing same identity does not erase current conversation', async () => {
  const { auth, chat } = setup(); await auth.login('A', 'test'); await chat.loadSessions();
  await auth.fetchUser();
  assert.equal(chat.currentMessages[0].content, 'A-PRIVATE');
});
test('completed stream uses persistent message ID', async () => {
  const { auth, chat } = setup(); await auth.login('A', 'test');
  await chat.sendMessageStream('A', 'question');
  assert.equal(chat.messages.A.at(-1).id, 'saved-id');
});
test('partial stream is retained and explicitly marked interrupted', async () => {
  const { auth, chat, api } = setup(); await auth.login('A', 'test');
  api.chatApi.streamChat = async function* () { yield { type: 'message', content: 'partial' }; };
  await chat.sendMessageStream('A', 'question');
  assert.equal(chat.messages.A.at(-1).metadata.interrupted, true);
  assert.match(chat.messages.A.at(-1).content, /partial.*\n\n.*中断/);
});
test('export iterates bounded pages without dropping later sessions', async () => {
  const calls = [];
  const api = loadApi({ get: async (_, { params }) => {
    calls.push(params);
    return Array.from({ length: params.skip === 0 ? 200 : 1 }, (_, i) => ({ id: String(params.skip + i) }));
  }});
  assert.equal((await api.sessionApi.listAll()).length, 201);
  assert.deepEqual(calls, [{ skip: 0, limit: 200 }, { skip: 200, limit: 200 }]);
});
test('HTTP stream parser rejects clean EOF without completion event', async () => {
  const api = loadApi({}, async () => new Response('data: {"type":"message","content":"partial"}\n\n'));
  await assert.rejects(async () => { for await (const _ of api.chatApi.streamChat({ session_id: 'A', content: 'q' })) {} }, /中断/);
});

test('login never persists token in localStorage', async () => {
  const { auth, saved } = setup(); await auth.login('A', 'test');
  assert.equal(saved.has('token'), false);
});
test('temporary settings failure preserves identity and token', async () => {
  const { auth, api } = setup(); await auth.login('A', 'test');
  api.authApi.getSettings = async () => { throw { response: { status: 503 } }; };
  assert.equal(await auth.fetchUser(), true);
  assert.equal(auth.user.id, 'A'); assert.equal(auth.token, 'token-A');
});
test('temporary profile failure keeps credentials while rejecting navigation verification', async () => {
  const { auth, api } = setup(); await auth.login('A', 'test');
  api.authApi.getMe = async () => { throw { response: { status: 503 } }; };
  await assert.rejects(auth.fetchUser()); assert.equal(auth.token, 'token-A');
});
test('stale unauthorized token cannot clear a newer login', async () => {
  const { auth } = setup(); await auth.login('A', 'test'); await auth.login('B', 'test');
  assert.equal(auth.invalidateSession('token-A'), false); assert.equal(auth.token, 'token-B');
  assert.equal(auth.invalidateSession('token-B'), true); assert.equal(auth.token, null);
});
test('logout revokes captured token and cannot clear a later session', async () => {
  const { auth, api } = setup(); await auth.login('A', 'test');
  const pending = deferred(); let revoked;
  api.authApi.logout = token => { revoked = token; return pending.promise; };
  const logout = auth.logout(); await auth.login('B', 'test'); pending.resolve({}); await logout;
  assert.equal(revoked, 'token-A'); assert.equal(auth.token, 'token-B');
});
test('late login response cannot restore a logged out identity', async () => {
  const { auth, api } = setup();
  const pending = deferred(); api.authApi.login = () => pending.promise;
  const login = auth.login('A', 'test');
  auth.logout();
  const rejected = assert.rejects(login, { name: 'AbortError' });
  pending.resolve({ access_token: 'late-token' }); await rejected;
  assert.equal(auth.token, null); assert.equal(auth.user, null);
});
test('finishing one stream preserves another active stream state', async () => {
  const {auth, chat, api} = setup(); await auth.login('A', 'test');
  const firstGate = deferred(), secondGate = deferred();
  api.chatApi.streamChat = async function* (data) {
    yield {type: 'message', content: 'partial'};
    await (data.content === 'first' ? firstGate.promise : secondGate.promise);
    yield {type: 'done', message_id: 'saved-' + data.content};
  };
  const first = chat.sendMessageStream('one', 'first');
  const second = chat.sendMessageStream('two', 'second');
  await new Promise(setImmediate);
  firstGate.resolve(); await first;
  assert.equal(chat.isTyping, true);
  secondGate.resolve(); await second;
  assert.equal(chat.isTyping, false);
});

test('server error event marks the response interrupted', async () => {
  const {auth, chat, api} = setup(); await auth.login('A', 'test');
  api.chatApi.streamChat = async function* () {
    yield {type: 'message', content: 'partial'};
    yield {type: 'error', content: 'upstream failed'};
  };
  const log = console.error; console.error = () => {};
  try { await chat.sendMessageStream('one', 'question'); }
  finally { console.error = log; }
  const reply = chat.messages.one.find(m => m.role === 'assistant');
  assert.equal(reply.metadata.interrupted, true);
  assert.match(reply.content, /partial/);
  assert.equal(chat.isTyping, false);
});

test('same millisecond requests keep independent message placeholders', async () => {
  const {auth, chat, api} = setup(); await auth.login('A', 'test');
  const gates = {FIRST: deferred(), SECOND: deferred()};
  api.chatApi.streamChat = async function* (data) {
    await gates[data.content].promise;
    yield {type: 'message', content: data.content};
    yield {type: 'done', message_id: 'saved-' + data.content};
  };
  const now = Date.now; Date.now = () => 123456;
  let first, second;
  try {
    first = chat.sendMessageStream('same', 'FIRST');
    second = chat.sendMessageStream('same', 'SECOND');
  } finally { Date.now = now; }
  assert.equal(new Set(chat.messages.same.map(m => m.id)).size, 4);
  gates.SECOND.resolve(); await second;
  gates.FIRST.resolve(); await first;
  const replies = chat.messages.same.filter(m => m.role === 'assistant');
  assert.deepEqual(replies.map(m => [m.id, m.content]), [['saved-FIRST','FIRST'],['saved-SECOND','SECOND']]);
});

test('same-session late history cannot overwrite a new streamed message', async () => {
  const {auth, chat, api} = setup(); await auth.login('A', 'test');
  const history = deferred(); api.sessionApi.getMessages = () => history.promise;
  const loading = chat.loadMessages('one');
  await chat.sendMessageStream('one', 'new question');
  history.resolve([{id: 'old', content: 'stale'}]); await loading;
  assert.equal(chat.messages.one.length, 2);
  assert.equal(chat.messages.one[1].content, 'answer');
});
test('malformed SSE followed by done cannot report success', async () => {
  for (const body of ['data: broken\n\ndata: {"type":"done"}\n\n', 'data: null\n\ndata: {"type":"done"}\n\n']) {
    const api = loadApi({}, async () => new Response(body));
    await assert.rejects(async () => { for await (const _ of api.chatApi.streamChat({session_id:'A',content:'q'})) {} }, /格式异常/);
  }
});
(async () => {
  for (const { name, run } of tests) { await run(); console.log('PASS', name); }
  console.log(`${tests.length} store tests passed`);
})().catch(error => { console.error(error); process.exitCode = 1; });
