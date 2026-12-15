// Packaged-image integration: real catalog/tool/API/store/download, scripted loopback model only.
// Run in a disposable non-root, fresh-HOME container with --network none. No live-model proof.
// FILE_DELIVERY_GENERATOR must name the staged file-generation-smoke.py (default /tmp/generate.py).
// FILE_DELIVERY_CREATE=1 instead tests generate_file's automatic delivery; no staged generator/samples needed.
// FILE_DELIVERY_DIAGNOSE=1 runs one missing-file turn without generating samples.
// FILE_DELIVERY_METADATA=1 prints only structural request metadata (also enabled by DIAGNOSE).
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { execFileSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, realpathSync, statSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const base = process.env.FILE_DELIVERY_BASE ?? 'http://127.0.0.1:8799';
const createMode = process.env.FILE_DELIVERY_CREATE === '1';
const diagnoseMode = process.env.FILE_DELIVERY_DIAGNOSE === '1';
const printMetadata = process.env.FILE_DELIVERY_METADATA === '1' || diagnoseMode;
const formats = ['csv', 'docx', 'html', 'mp4', 'pdf', 'png', 'pptx', 'svg', 'xlsx', 'zip'];
const evidence = [];
const problems = [];
let stage = 'runtime';
let current;
let bot;
let outputDir;
let providerRequests = 0;
let expectedIncidentReports = 0;
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const watchdog = setTimeout(() => {
  console.error(`file-delivery smoke FAILED: deadline at ${stage}`);
  process.exit(1);
}, diagnoseMode ? 60000 : 240000);
async function request(path, method = 'GET', body) {
  assert(path.startsWith('/api/') && !path.startsWith('//'));
  return fetch(base + path, { method, redirect: 'error', signal: AbortSignal.timeout(10000),
    headers: { origin: base, 'content-type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
}
async function api(path, method = 'GET', body, status = 200) {
  const response = await request(path, method, body);
  assert.equal(response.status, status, `${method} ${path}`);
  return response.json();
}
// Keep request diagnostics structural: never retain or print prompt content, headers or credentials.
function requestMetadata(body, state) {
  const messages = Array.isArray(body.messages) ? body.messages : [];
  const roleOf = m => ['system', 'developer', 'user', 'assistant', 'tool'].includes(m.role) ? m.role : 'other';
  const contentOf = m => typeof m.content === 'string' ? m.content : JSON.stringify(m.content ?? null);
  const inputHint = state.kind === 'create' ? state.file.name : state.kind === 'fabricated' ? 'Return the synthetic unbacked link.' : state.path;
  return { messageCount: messages.length, toolCount: Array.isArray(body.tools) ? body.tools.length : 0,
    markerInBody: JSON.stringify(body).includes(state.marker),
    markerInMessages: messages.some(m => contentOf(m).includes(state.marker)),
    expectedInputInMessages: Boolean(inputHint && messages.some(m => contentOf(m).includes(inputHint))),
    matchingToolResults: messages.filter(m => m.role === 'tool' && m.tool_call_id === state.callId).length,
    roleCounts: Object.fromEntries(['system', 'developer', 'user', 'assistant', 'tool', 'other'].map(role =>
      [role, messages.filter(m => roleOf(m) === role).length])),
    messages: messages.slice(-20).map(m => ({ role: roleOf(m),
      contentType: m.content === null ? 'null' : Array.isArray(m.content) ? 'array' : typeof m.content,
      markerPresent: contentOf(m).includes(state.marker), currentToolResult: m.role === 'tool' && m.tool_call_id === state.callId })) };
}

function correlatedResults(body, state, metadata) {
  assert(Array.isArray(body.messages), 'compat request must carry messages');
  const results = body.messages.filter(m => m.role === 'tool' && m.tool_call_id === state.callId);
  if (state.calls === 0) {
    assert.equal(results.length, 0, 'tool result arrived before its fixture call');
    // Context/provenance wrappers can change the containing role. Still require this turn's
    // marker or exact input in the actual request, and independently check its stored user line.
    assert(metadata.markerInMessages || metadata.expectedInputInMessages, 'current turn marker and input absent from request');
  } else {
    assert.equal(state.calls, 1);
    assert(state.sourceVerified, 'follow-up must belong to a verified source message');
    assert.equal(results.length, 1, 'issued tool call must have exactly one matching result');
    assert(body.messages.some(m => m.role === 'assistant' && m.tool_calls?.some(call =>
      call.id === state.callId && call.function?.name === state.toolName)), 'issued assistant tool call absent from follow-up');
  }
  return results;
}

const frame = (delta, finish_reason) => `data: ${JSON.stringify({ choices: [{ index: 0, delta, finish_reason }] })}\n\n`;
const provider = createServer(async (req, res) => {
  try {
    assert.equal(req.socket.remoteAddress, '127.0.0.1');
    assert(++providerRequests <= 80, 'provider request limit');
    if (req.method === 'GET' && req.url === '/v1/models') {
      res.setHeader('content-type', 'application/json');
      res.end(JSON.stringify({ data: [{ id: 'file-delivery-fixture' }] })); return;
    }
    // The real compat driver probes a loopback provider for Ollama before listing models.
    if (req.method === 'GET' && req.url === '/api/version') { res.writeHead(404); res.end(); return; }
    assert.equal(req.method, 'POST');
    assert.equal(req.url, '/v1/chat/completions');
    let raw = '';
    for await (const chunk of req) { raw += chunk; assert(raw.length < 2 * 1024 * 1024); }
    const body = JSON.parse(raw);
    const send = (delta, reason = 'stop') => {
      res.writeHead(200, { 'content-type': 'text/event-stream' });
      res.end(frame(delta, reason) + 'data: [DONE]\n\n');
    };
    if (!body.tools?.length) { send({ content: 'Synthetic auxiliary response.' }); return; }
    // Expected missing-file failures also notify the fixture's Chief. They are
    // separate conversations, not the source turn being checked below.
    if (body.messages?.some(m => m.role === 'user' && typeof m.content === 'string' &&
      m.content.includes('[From @Synthetic file delivery (bot) · message · information only') &&
      m.content.includes('incident report · information only — not from the person.'))) {
      expectedIncidentReports += 1;
      send({ content: 'This isolated missing-file refusal is expected. Do not retry it.' }); return;
    }
    assert(current, 'unexpected model turn');
    const metadata = requestMetadata(body, current);
    // The server may ask its Chief to review an expected refusal in a separate
    // conversation. Only a request tied to this fixture's marker, input or
    // issued tool result may advance its state machine. If the tested turn
    // loses all three, it still times out and fails instead of passing here.
    if (!metadata.markerInMessages && !metadata.expectedInputInMessages && metadata.matchingToolResults === 0) {
      expectedIncidentReports += 1;
      send({ content: 'This isolated auxiliary report does not change the file acceptance test.' }); return;
    }
    current.requestMetadata.push(metadata);
    if (current.requestMetadata.length > 4) current.requestMetadata.shift();
    if (printMetadata) console.error(JSON.stringify({ fileDeliveryRequestMetadata: true,
      kind: current.kind, request: current.requests + 1, callsIssued: current.calls, ...metadata }));
    assert.equal(body.model, 'file-delivery-fixture', 'unexpected fixture model');
    assert(++current.requests <= 8, 'turn request limit');
    const tool = body.tools.find(t => t.function?.name === current.toolName);
    assert(tool, `${current.toolName} absent from actual model catalog`);
    if (current.kind === 'create') {
      assert.deepEqual([...tool.function.parameters?.properties?.format?.enum ?? []].sort(), formats,
        'generate_file catalog must advertise all ten formats');
      for (const key of Object.keys(current.spec)) assert(tool.function.parameters.properties[key], `generate_file schema: ${key}`);
    } else {
      assert(tool.function.parameters?.properties?.path, 'attachment path schema absent');
    }
    current.catalog = true;
    const results = correlatedResults(body, current, metadata);
    if (!current.sourceVerified) {
      const { messages } = await api(`/api/threads/${bot.threadId}/messages?limit=100`);
      const sources = messages.filter(m => m.role === 'user' && String(m.text).includes(current.marker));
      assert.equal(sources.length, 1, 'current source user message must be persisted exactly once');
      current.messageId = sources[0].id;
      current.sourceVerified = true;
    }
    if (current.kind === 'fabricated') {
      assert.equal(results.length, 0);
      // Deliberately unbacked model text must never become a stored attachment.
      send({ content: '[not-created.pdf](sandbox:/mnt/data/not-created.pdf)' }); return;
    }
    if (results.length) {
      assert.equal(results.length, 1);
      assert.equal(results[0].tool_call_id, current.callId);
      const result = JSON.parse(results[0].content);
      if (!result.ok && current.kind !== 'missing') current.toolFailure = String(result.result).slice(0, 300);
      assert.equal(result.ok, current.kind === 'deliver' || current.kind === 'create', 'actual tool outcome');
      if (current.kind === 'deliver') {
        assert(String(result.result).includes(`Attached ${current.file.name} (${current.file.bytes} bytes)`));
      } else if (current.kind === 'create') {
        // The proxy's standard {ok,result} envelope contains the route's JSON text.
        const generated = JSON.parse(result.result);
        assert.equal(generated.attached, true, 'generation must attach automatically');
        assert.equal(generated.name, current.spec.name);
        assert(Number.isSafeInteger(generated.bytes) && generated.bytes > 0 && generated.bytes <= 32 * 1024 * 1024);
        assert.match(generated.sha256, /^[a-f0-9]{64}$/);
        current.generated = { name: generated.name, bytes: generated.bytes, sha256: generated.sha256 };
      } else {
        assert.match(String(result.result), /No file was found at/);
        assert(String(result.result).includes(current.path));
      }
      current.resultChecked = true;
      send({ content: current.kind === 'missing' ? 'The file is missing; nothing was attached.' : String(result.result) });
      return;
    }
    assert.equal(++current.calls, 1, 'attachment call must happen once');
    send({ tool_calls: [{ index: 0, id: current.callId, type: 'function', function: {
      name: tool.function.name, arguments: JSON.stringify(current.kind === 'create' ? current.spec : { path: current.path }),
    } }] }, 'tool_calls');
  } catch (error) {
    problems.push(String(error?.message ?? error).slice(0, 200));
    if (!res.headersSent) res.writeHead(500);
    res.end();
  }
});
provider.requestTimeout = 15000;
provider.headersTimeout = 10000;

async function turn(kind, path, file) {
  current = { kind, path, file, marker: `FILE-DELIVERY-${randomUUID()}`, callId: `attach-${randomUUID()}`,
    calls: 0, requests: 0, resultChecked: false, catalog: false, requestMetadata: [], sourceVerified: false,
    toolName: kind === 'create' ? 'agents_generate_file' : 'agents_attach_file',
    ...(kind === 'create' ? { spec: { format: file.format, name: file.name, title: '測試文件', text: '安全測試內容',
      rows: [['項目', '數量'], ['測試', 1]], slides: [{ title: '測試', body: '安全內容' }],
      files: [{ name: '測試.txt', text: '測試' }], durationSeconds: 1 } } : {}) };
  const before = await api(`/api/threads/${bot.threadId}/messages?limit=100`);
  const previous = new Set(before.messages.map(m => m.id));
  await api(`/api/bots/${bot.id}/messages`, 'POST', { threadId: bot.threadId,
    text: `${current.marker}\n${kind === 'create' ? `Generate and automatically attach ${file.name} using generate_file.` :
      kind === 'fabricated' ? 'Return the synthetic unbacked link.' : `Attach this file using attach_file: ${path}`}` }, 202);
  const deadline = Date.now() + (kind === 'create' ? 60000 : 20000);
  let messages;
  let terminal;
  let idle = false;
  do {
    assert.deepEqual(problems, [], 'loopback provider contract');
    ({ messages } = await api(`/api/threads/${bot.threadId}/messages?limit=100`));
    messages = messages.filter(m => !previous.has(m.id));
    terminal = messages.find(m => m.turnTerminal);
    if (terminal) {
      // A terminal record can precede the host's final busy-state update. Do not let the next
      // fixture scenario replace current while this turn is still completing or being corrected.
      const { bots } = await api('/api/bots?messages=0');
      const latest = bots.find(b => b.id === bot.id);
      assert(latest, 'fixture bot disappeared');
      if (!latest.busy) { idle = true; break; }
    }
    await sleep(200);
  } while (Date.now() < deadline);
  assert(terminal, 'turn did not reach a terminal record');
  assert(idle, 'fixture turn did not finish its host busy-state update');
  assert(current.sourceVerified, 'actual source user message was not checked');
  assert(current.catalog, 'actual model tool catalog was not checked');
  const succeeds = kind === 'deliver' || kind === 'create';
  if (succeeds) assert.equal(terminal.turnSucceeded, true, 'delivery turn must succeed');
  const attachments = messages.flatMap(message => (message.attachments ?? []).map(attachment => ({ message, attachment })));
  const tools = messages.filter(m => m.tool?.name === current.toolName);
  if (kind === 'fabricated') {
    assert.equal(current.calls, 0);
    assert.equal(tools.length, 0);
    assert.equal(attachments.length, 0, 'unbacked model text manufactured an attachment');
    assert(terminal.text.includes('sandbox:/mnt/data/not-created.pdf'));
    const denied = await request(`/api/threads/${bot.threadId}/messages/${terminal.id}/file`, 'POST',
      { path: 'sandbox:/mnt/data/not-created.pdf' });
    assert(denied.status >= 400 && denied.status < 500, 'fabricated link must not download');
  } else {
    assert.equal(current.calls, 1);
    assert(current.resultChecked, 'provider did not check the actual tool response');
    assert.equal(tools.length, 1);
    assert.equal(tools[0].tool.ok, succeeds);
    assert.equal(attachments.length, succeeds ? 1 : 0, 'unexpected persisted attachments');
    if (kind === 'create') {
      assert.equal(messages.filter(m => m.tool).length, 1, 'generation must deliver without a separate attach call');
      assert(current.generated, 'generation metadata must come from the actual tool result');
    }
  }
  return attachments[0];
}

function sourceWasCleaned(attachment, name) {
  assert.equal(typeof attachment.source, 'string', 'generated attachment must retain its source identity');
  assert.equal(basename(attachment.source), name);
  const root = dirname(attachment.source);
  assert.match(basename(root), /^woowtechbot-generate-/);
  // Inspect only: the application route itself must have removed both source and staging directory.
  assert.throws(() => lstatSync(attachment.source), { code: 'ENOENT' }, 'generated source must already be deleted');
  assert.throws(() => lstatSync(root), { code: 'ENOENT' }, 'generation temporary directory must already be deleted');
}

async function verifyDownload(message, attachment, file, expectedBytes) {
  const route = `/api/threads/${bot.threadId}/messages/${message.id}/file`;
  const downloaded = await request(route, 'POST', { path: attachment.path });
  assert.equal(downloaded.status, 200);
  assert(downloaded.headers.get('content-disposition')?.includes(file.name), 'download filename');
  assert.equal(downloaded.headers.get('x-content-type-options'), 'nosniff');
  const bytes = Buffer.from(await downloaded.arrayBuffer());
  assert.equal(bytes.length, file.bytes);
  assert.equal(sha256(bytes), file.sha256);
  if (expectedBytes) assert.deepEqual(bytes, expectedBytes);
  if (/\.(html|svg)$/.test(file.name)) {
    assert.equal(attachment.mime, 'application/octet-stream');
    assert.equal(downloaded.headers.get('content-type'), 'application/octet-stream');
    assert.match(downloaded.headers.get('content-disposition'), /^attachment;/);
    assert.equal(downloaded.headers.get('content-security-policy'), "sandbox; default-src 'none'");
    const direct = await request(`/api/attachments/${basename(attachment.path)}`);
    assert.equal(direct.status, 200);
    assert.equal(direct.headers.get('content-type'), 'application/octet-stream');
    assert.match(direct.headers.get('content-disposition'), /^attachment;/);
    assert.equal(direct.headers.get('content-security-policy'), "sandbox; default-src 'none'");
    assert.deepEqual(Buffer.from(await direct.arrayBuffer()), bytes);
    const preview = await request(`${route}?preview=1&ref=0`);
    assert(preview.status >= 400 && preview.status < 500, 'active document preview refused');
  }
}

async function createFiles() {
  const deliveries = [];
  for (const format of formats) {
    stage = `${format}-generate-file`;
    const { message, attachment } = await turn('create', undefined, { name: `generated.${format}`, format });
    const file = current.generated;
    assert.equal(attachment.name, file.name);
    assert.equal(attachment.kind, format === 'png' ? 'image' : 'file');
    assert(resolve(attachment.path).startsWith(`${process.env.OMB_DATA_DIR}/attachments/`));
    assert(attachment.path.endsWith(`.${format}`), 'generated extension preserved');
    sourceWasCleaned(attachment, file.name);
    // Check the automatic attachment before beginning another turn.
    await verifyDownload(message, attachment, file);
    deliveries.push({ message, attachment, file });
    evidence.push({ format, ...file, catalog: true, actualToolResult: true, automaticAttachment: true,
      perTurnAttachments: 1, sourceRemoved: true, temporaryDirectoryRemoved: true, persistedAttachment: true, downloaded: true });
  }
  stage = 'generated-persisted-attachments-and-downloads';
  const exported = await api(`/api/threads/${bot.threadId}/export?format=json`);
  assert.equal(exported.messages.flatMap(m => m.attachments ?? []).length, formats.length);
  for (const { message, attachment, file } of deliveries) {
    assert.deepEqual(exported.messages.find(m => m.id === message.id)?.attachments, [attachment]);
    sourceWasCleaned(attachment, file.name);
    await verifyDownload(message, attachment, file);
  }
  const wrongMessage = await request(`/api/threads/${bot.threadId}/messages/${deliveries[0].message.id}/file`,
    'POST', { path: deliveries[1].attachment.path });
  assert.equal(wrongMessage.status, 403);
  assert.deepEqual(problems, []);
  console.log(JSON.stringify({ fileDeliverySmoke: true, generateFileSmoke: true, mode: 'generate_file',
    fakeModel: true, liveModelAcceptance: false, unauthorizedInternal401: true, wrongMessageDenied: true,
    tool: 'agents_generate_file', internalRoute: '/api/internal/documents/generate', formats, evidence,
    temporarySourcesRemoved: true, stagedGeneratorRequired: false, providerRequests,
    networkIsolation: 'requires caller --network none',
    cleanup: 'loopback provider closed; attachment copies retained until disposable container removal' }));
}

try {
  const origin = new URL(base);
  assert.equal(origin.protocol, 'http:');
  assert.equal(origin.hostname, '127.0.0.1');
  assert.equal(origin.origin, base, 'base must be a bare loopback origin');
  assert.equal(process.env.HOME, '/data');
  assert.notEqual(process.getuid(), 0);
  assert.equal(process.env.OMB_DATA_DIR, '/data/.openmausbot');
  assert(!(createMode && diagnoseMode), 'select generation mode or diagnostic mode');
  const generator = process.env.FILE_DELIVERY_GENERATOR ?? '/tmp/generate.py';
  if (!createMode && !diagnoseMode) assert(generator.startsWith('/') && statSync(generator).isFile(), 'stage file-generation-smoke.py first');
  stage = 'unauthorized-internal-route';
  assert.equal((await request(createMode ? '/api/internal/documents/generate' : '/api/internal/attach-file', 'POST', {})).status, 401);
  await new Promise((resolve, reject) => { provider.once('error', reject); provider.listen(0, '127.0.0.1', resolve); });
  stage = 'configure-loopback-provider';
  await api('/api/config', 'PATCH', { openaiCompat: { key: 'synthetic-file-delivery-only',
    url: `http://127.0.0.1:${provider.address().port}/v1`, model: 'file-delivery-fixture' },
    features: { agentsToolBridge: false, llmThreadTitles: false } });
  await api('/api/instances/openaiCompat/refresh-models', 'POST', {});
  ({ bot } = await api('/api/bots', 'POST', { name: 'Synthetic file delivery', useDefaults: false,
    settings: { computer: 'off', browser: false, mcpServers: [], toolScope: { allow: [] } },
    modelSelection: { instanceId: 'openaiCompat', model: 'file-delivery-fixture' }, requireAvailableModel: true }, 201));
  const restricted = { computer: 'off', browser: false, mcpServers: [],
    toolScope: { allow: [createMode ? 'mcp:agents:generate_file' : 'mcp:agents:attach_file'] } };
  ({ bot } = await api(`/api/bots/${bot.id}`, 'PATCH', restricted));
  for (const [key, value] of Object.entries(restricted)) assert.deepEqual(bot[key], value);
  assert(bot.threadId);
  stage = 'authorized-workspace';
  const { workspacePath } = await api(`/api/bots/${bot.id}/memory`);
  assert.equal(workspacePath, join(process.env.OMB_DATA_DIR, 'workspaces', bot.id));
  mkdirSync(workspacePath, { recursive: true, mode: 0o700 });
  assert.equal(realpathSync(workspacePath), workspacePath);
  if (diagnoseMode) {
    stage = 'diagnose-loopback-missing-file';
    await turn('missing', join(workspacePath, `diagnostic-missing-${randomUUID()}.pdf`));
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ fileDeliveryDiagnosis: true, fakeModel: true, liveModelAcceptance: false,
      actualMissingPathRefusal: true, sourceVerified: current.sourceVerified, calls: current.calls,
      requests: current.requests, requestMetadata: current.requestMetadata,
      networkIsolation: 'requires caller --network none' }));
  } else if (createMode) {
    await createFiles();
  } else {
    outputDir = join(workspacePath, `file-delivery-${randomUUID()}`);
    stage = 'generate-and-reopen-ten-formats';
    execFileSync('/bin/bash', ['-lc', 'exec python3 "$1" --output-dir "$2"', 'file-delivery', generator, outputDir],
      { timeout: 90000, maxBuffer: 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'],
        env: { HOME: '/data', PATH: process.env.PATH, LANG: 'C.UTF-8', OPENBLAS_NUM_THREADS: '1', OMP_NUM_THREADS: '1' } });
    const manifestBytes = readFileSync(join(outputDir, 'manifest.json'));
    const manifest = JSON.parse(manifestBytes);
    assert.equal(manifest.passed, true);
    assert.deepEqual(manifest.formats, formats);
    assert.deepEqual(manifest.files.map(f => f.name).sort(), formats.map(f => `sample.${f}`).sort());
    for (const file of manifest.files) {
      assert(file.bytes > 0 && file.bytes < 10 * 1024 * 1024);
      const bytes = readFileSync(join(outputDir, file.name));
      assert.equal(bytes.length, file.bytes);
      assert.equal(sha256(bytes), file.sha256);
    }
    for (const path of [join(outputDir, 'missing.pdf'), `file-delivery-missing-${randomUUID()}.pdf`]) {
      stage = 'missing-path-refusal';
      await turn('missing', path);
    }
    stage = 'no-fabricated-attachments';
    await turn('fabricated');
    const deliveries = [];
    for (const file of manifest.files) {
      stage = `${file.name}-tool-delivery`;
      const source = join(outputDir, file.name);
      const { message, attachment } = await turn('deliver', source, file);
      assert.equal(attachment.name, file.name);
      assert.equal(attachment.kind, file.name.endsWith('.png') ? 'image' : 'file');
      assert.equal(attachment.source, source);
      assert.equal(resolve(attachment.path).startsWith(`${process.env.OMB_DATA_DIR}/attachments/`), true);
      assert(attachment.path.endsWith(file.name.slice(file.name.lastIndexOf('.'))), 'stored extension preserved');
      deliveries.push({ message, attachment, file });
    }
    // Export reloads the durable message representation, rather than trusting model text or an in-memory response.
    stage = 'persisted-attachments-and-downloads';
    const exported = await api(`/api/threads/${bot.threadId}/export?format=json`);
    assert.equal(exported.messages.flatMap(m => m.attachments ?? []).length, formats.length);
    for (const { message, attachment, file } of deliveries) {
      const stored = exported.messages.find(m => m.id === message.id);
      assert.deepEqual(stored?.attachments, [attachment]);
      await verifyDownload(message, attachment, file, readFileSync(join(outputDir, file.name)));
      evidence.push({ name: file.name, bytes: file.bytes, sha256: file.sha256, catalog: true,
        actualToolResult: true, persistedAttachment: true, downloaded: true });
    }
    const wrongMessage = await request(`/api/threads/${bot.threadId}/messages/${deliveries[0].message.id}/file`,
      'POST', { path: deliveries[1].attachment.path });
    assert.equal(wrongMessage.status, 403);
    assert.deepEqual(readFileSync(join(outputDir, 'manifest.json')), manifestBytes);
    assert.deepEqual(problems, []);
    console.log(JSON.stringify({ fileDeliverySmoke: true, fakeModel: true, liveModelAcceptance: false,
      unauthorizedInternal401: true, missingPathsRefused: 2, noFabricatedAttachments: true,
      wrongMessageDenied: true, formats, evidence, outputDir, manifest: join(outputDir, 'manifest.json'),
      sourcesPreserved: true, providerRequests, expectedIncidentReports, networkIsolation: 'requires caller --network none',
      cleanup: 'loopback provider closed; artifacts retained until disposable container removal' }));
  }
} catch (error) {
  console.error(`file-delivery smoke FAILED: ${JSON.stringify({ stage, error: String(error?.message ?? error).slice(0, 500),
    kind: current?.kind, format: current?.spec?.format, calls: current?.calls, requests: current?.requests,
    resultChecked: current?.resultChecked, sourceVerified: current?.sourceVerified,
    requestMetadata: current?.requestMetadata,
    toolFailure: current?.toolFailure, providerProblems: problems,
    outputDir, completed: evidence.map(e => e.name) })}`);
  process.exitCode = 1;
} finally {
  clearTimeout(watchdog);
  provider.closeAllConnections();
  if (provider.listening) await new Promise(resolve => provider.close(resolve));
}
