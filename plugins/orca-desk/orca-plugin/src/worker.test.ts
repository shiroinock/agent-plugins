// ワーカーがブラウザのタブを開くとき、同じ URL のタブがあれば前に出し、無ければ作る。
// orca の CLI は偽物(引数を控え、tab list に決めた答えを返す)。本物の Orca には触れない。
import { afterEach, assert, mockHost, mountWorker, test, type TestWorker } from 'orca/testing'
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import * as worker from './worker'
import { addTicket } from '../lib/store.mjs'

let w: TestWorker | undefined
// 見張り(fs.watch)を止める。残すとプロセスが終わらない。
afterEach(() => w?.deactivate())

function fixture(listing: 'same' | 'other' | 'fail') {
  const base = mkdtempSync(join(tmpdir(), 'inbox-worker-'))
  const ws = join(base, 'ws')
  mkdirSync(ws)
  const png = join(ws, 'a.png')
  writeFileSync(png, Buffer.from('89504e470d0a1a0a', 'hex'))
  process.env.ORCA_DESK_STATE = join(base, 'state')
  const t = addTicket({ kind: 'read', title: 'Q', targets: [{ kind: 'image', path: png }], deliverTo: { kind: 'reply', id: 'm' } }) as { id: string }
  const url = pathToFileURL(png).href
  const tabs = listing === 'same' ? [{ browserPageId: 'page-1', url }] : [{ browserPageId: 'page-2', url: 'file:///other.png' }]
  writeFileSync(join(base, 'tabs.json'), JSON.stringify({ ok: true, result: { tabs } }))
  const log = join(base, 'calls.log')
  const cli = join(base, 'orca')
  writeFileSync(
    cli,
    `#!/bin/sh\necho "$*" >> '${log}'\nif [ "$1 $2" = "tab list" ]; then ${listing === 'fail' ? 'exit 1' : `cat '${join(base, 'tabs.json')}'`}; fi\nexit 0\n`
  )
  chmodSync(cli, 0o755)
  const host = mockHost({
    settings: { orcaCli: cli },
    results: { 'workspace.list': { workspaces: [{ id: 'w1', kind: 'folder', name: 'ws', path: ws, branch: null, hostId: 'local' }], truncated: false } }
  })
  const calls = () => readFileSync(log, 'utf8').trim().split('\n')
  return { host, id: t.id, ws, url, calls }
}

test('同じ URL のタブがあれば、作らずに前に出す', async () => {
  const f = fixture('same')
  w = await mountWorker(worker, { host: f.host })
  await w.request('inbox.openTarget', { id: f.id, index: 0, mode: 'browser' })
  assert.deepEqual(f.calls(), [`tab list --worktree path:${f.ws} --json`, `tab switch --page page-1 --worktree path:${f.ws} --focus --json`])
})

test('同じ URL のタブが無ければ作る', async () => {
  const f = fixture('other')
  w = await mountWorker(worker, { host: f.host })
  await w.request('inbox.openTarget', { id: f.id, index: 0, mode: 'browser' })
  assert.deepEqual(f.calls(), [`tab list --worktree path:${f.ws} --json`, `tab create --url ${f.url} --worktree path:${f.ws} --focus --json`])
})

test('探すのに失敗したら、黙って作る', async () => {
  const f = fixture('fail')
  w = await mountWorker(worker, { host: f.host })
  await w.request('inbox.openTarget', { id: f.id, index: 0, mode: 'browser' })
  assert.deepEqual(f.calls(), [`tab list --worktree path:${f.ws} --json`, `tab create --url ${f.url} --worktree path:${f.ws} --focus --json`])
})
