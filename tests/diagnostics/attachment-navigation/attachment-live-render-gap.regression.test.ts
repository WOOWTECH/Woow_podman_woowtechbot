// @vitest-environment happy-dom
import { createElement, type Dispatch } from 'react';
import { flushSync } from 'react-dom';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import type { Action, AppState, Bot, Message } from '@/state/store';

vi.mock('./DesktopCapabilities', async (original) => ({
  ...await original<typeof import('./DesktopCapabilities')>(),
  useDesktopCapabilities: () => ({ capabilities: { dictation: { available: false }, host: { packaged: true, platform: 'other' }, localComputer: { available: false } }, ready: true }),
}));
vi.mock('@/lib/analytics', () => ({ track: vi.fn() }));
vi.mock('@/lib/cloud-guest', () => ({ useCanWriteIn: () => true, useReactor: () => 'user' }));
vi.mock('@/lib/interface-mode', () => ({ useAdvancedMode: () => false, setAdvancedMode: vi.fn() }));

class FixtureEventSource {
  static current: FixtureEventSource;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string; lastEventId?: string }) => void) | null = null;
  constructor(readonly url: string) { FixtureEventSource.current = this; }
  close() {}
  send(frame: object, id?: string) { this.onmessage?.({ data: JSON.stringify(frame), lastEventId: id }); }
}
const { StoreProvider, useStore } = await import('@/state/store');
const { useStoreSelector } = await import('@/state/store-select');
const { ChatView } = await import('./ChatView');
const tasks = ['a', 'b'].map(threadId => ({ threadId, title: threadId, createdAt: 1, approvalMode: 'ask' as const }));
const rootMessage = (threadId: string): Message => ({ id: `root-${threadId}`, parentId: null, at: 1, role: 'user', kind: 'text', text: `Request ${threadId}` });
const attachment = (id: string, parentId: string, name: string): Message => ({
  id, parentId, at: 2, role: 'bot', kind: 'text', text: '',
  attachments: [{ kind: 'file', path: `/fixture/${name}`, name, mime: 'application/pdf' }],
});
const bot = (threadId: string, messages: Message[]): Bot => ({
  id: 'bot', threadId, name: 'Fixture', title: '', description: '', color: 'green',
  notifications: false, unread: false, messages, activeLeafId: messages.at(-1)?.id ?? null,
  tasks, modelSelection: { instanceId: 'fake', model: 'fixture' },
});
const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } });
let state!: AppState;
let dispatch!: Dispatch<Action>;
function Observe() { ({ state, dispatch } = useStore()); return null; }
function Shell() {
  const current = useStoreSelector(s => s.bots.find(b => b.id === 'bot'));
  return current ? createElement(ChatView, { bot: current }) : null;
}
let root: Root | undefined;
let container: HTMLDivElement | undefined;
afterEach(() => {
  if (root) flushSync(() => root!.unmount());
  container?.remove();
  root = undefined;
  vi.unstubAllGlobals();
});

async function mountFixture() {
  const first = attachment('file-1', 'root-a', 'file1.pdf');
  vi.stubGlobal('EventSource', FixtureEventSource);
  vi.stubGlobal('fetch', async (input: string | URL | Request) => {
    const path = String(input);
    if (path.startsWith('/api/bots?')) return json({ bots: [bot('a', [rootMessage('a'), first])], groups: [] });
    if (path.startsWith('/api/instances')) return json({ instances: [] });
    if (path.startsWith('/api/routines')) return json({ routines: [], runs: [] });
    if (path.startsWith('/api/webhooks')) return json({ webhooks: [], attempts: [] });
    if (path.startsWith('/api/')) return json({});
    throw new Error(`Unexpected non-local fixture request: ${path}`);
  });
  container = document.createElement('div'); document.body.append(container); root = createRoot(container);
  flushSync(() => root!.render(createElement(StoreProvider, null, createElement(Observe), createElement(Shell))));
  FixtureEventSource.current.send({ kind: 'hello', resumed: false, cursor: 'fixture:0' });
  await vi.waitFor(() => expect(state.hydrated).toBe(true));
  await vi.waitFor(() => expect(container!.textContent).toContain('file1.pdf'));
}
const activity: Message = { id: 'activity', parentId: 'file-1', at: 2, role: 'bot', kind: 'text', text: 'middle activity' };
const later = Array.from({length: 5}, (_, n) => attachment(`file-${n + 2}`, n === 0 ? 'activity' : `file-${n + 1}`, `file${n + 2}.pdf`));
const deliver = (message: Message) => FixtureEventSource.current.send({kind: 'message', threadId: 'a', message});

it('renders all six ordered attachment events through the actual store and ChatView', async () => {
  await mountFixture();
  deliver(activity);
  for (const message of later) deliver(message);
  await vi.waitFor(() => expect(state.bots[0].activeLeafId).toBe('file-6'));
  await vi.waitFor(() => expect(container!.textContent).toContain('file6.pdf'));
  for (let n = 1; n <= 6; n++) expect(container!.textContent).toContain(`file${n}.pdf`);
});

it('observes hidden attachments when a synthetic intermediate parent arrives after its children', async () => {
  await mountFixture();
  for (const message of later) deliver(message);
  await vi.waitFor(() => expect(state.bots[0].messages.some(message => message.id === 'file-6')).toBe(true));
  expect(state.bots[0].activeLeafId).toBe('file-1');
  expect(container!.textContent).toContain('file1.pdf');
  for (let n = 2; n <= 6; n++) expect(container!.textContent).not.toContain(`file${n}.pdf`);
  deliver(activity);
  await vi.waitFor(() => expect(state.bots[0].activeLeafId).toBe('activity'));
  await vi.waitFor(() => expect(container!.textContent).toContain('middle activity'));
  expect(state.bots[0].messages.filter(message => /^file-[1-6]$/.test(message.id))).toHaveLength(6);
  for (let n = 2; n <= 6; n++) expect(container!.textContent).not.toContain(`file${n}.pdf`);
});
