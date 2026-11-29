import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { addTicket, appendEntry, checkTarget, closeTicket, imageDataUrl, imagePath, listTickets, markDelivery, parseTarget, readTicket, sanitizeTicket } from '../lib/store.mjs'

const root = () => mkdtempSync(join(tmpdir(), 'inbox-'))

test('足す・答える・届けた控え・閉じる', () => {
  const r = root()
  const t = addTicket({ kind: 'decide', urgency: 'now', title: 'Q', choices: [{ id: 'y', label: 'はい' }], deliverTo: { kind: 'send', to: 'dispatch:ctx_1' } }, r)
  assert.equal(t.status, 'user')
  const { ticket, entry } = appendEntry(t.id, { by: 'user', choice: 'y' }, r)
  assert.equal(ticket.status, 'agent')
  assert.equal(entry.delivery.state, 'pending')
  markDelivery(t.id, entry.seq, { state: 'sent', messageId: 'm1' }, r)
  assert.equal(readTicket(t.id, r).thread[1].delivery.state, 'sent')
  appendEntry(t.id, { by: '窓口', text: '了解' }, r)
  assert.equal(readTicket(t.id, r).status, 'user')
  closeTicket(t.id, '窓口', undefined, r)
  assert.equal(listTickets(r)[0].status, 'done')
  assert.throws(() => appendEntry(t.id, { by: 'user', text: 'x' }, r), /済み/)
})

test('選択肢に無いもの・形の違う id・http でないリンクは断る', () => {
  const r = root()
  const t = addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'reply', id: 'm' } }, r)
  assert.throws(() => appendEntry(t.id, { by: 'user', choice: 'nope' }, r), /選択肢/)
  assert.throws(() => readTicket('../x', r), /形/)
  assert.throws(() => addTicket({ kind: 'read', title: 'Q', links: [{ url: 'file:///etc/passwd' }], deliverTo: { kind: 'reply', id: 'm' } }, r), /リンク/)
})

test('画像はチケットのフォルダに写し、data: URL で読める', () => {
  const r = root()
  const png = join(r, 'a b.png')
  writeFileSync(png, Buffer.from([0x89, 0x50, 0x4e, 0x47]))
  const t = addTicket({ kind: 'read', title: 'Q', images: [png], deliverTo: { kind: 'reply', id: 'm' } }, r)
  assert.equal(t.images[0].file, 'files/a_b.png')
  assert.match(imageDataUrl(t.id, t.images[0].file, r), /^data:image\/png;base64,/)
  assert.throws(() => imageDataUrl(t.id, '../../x.png', r), /形/)
  assert.throws(() => imagePath(t.id, 'files/x.command', r), /形/)
  symlinkSync(join(r, 'a b.png'), join(r, t.id, 'files', 'link.png'))
  assert.throws(() => imagePath(t.id, 'files/link.png', r), /形/)
  assert.throws(() => imageDataUrl(t.id, 'files/link.png', r), /形/)
})

test('`.` の続く画像の名前は縮めて写し、開ける', () => {
  const r = root()
  const png = join(r, 'shot..png')
  writeFileSync(png, Buffer.from([0x89, 0x50, 0x4e, 0x47]))
  const t = addTicket({ kind: 'read', title: 'Q', images: [png], deliverTo: { kind: 'reply', id: 'm' } }, r)
  assert.equal(t.images[0].file, 'files/shot.png')
  assert.match(imageDataUrl(t.id, t.images[0].file, r), /^data:image\/png;base64,/)
})

test('画像で断られたら、チケットのフォルダを残さない', () => {
  const r = root()
  const txt = join(r, 'a.txt')
  writeFileSync(txt, 'x')
  assert.throws(() => addTicket({ kind: 'read', title: 'Q', images: [txt], deliverTo: { kind: 'reply', id: 'm' } }, r), /画像/)
  assert.deepEqual(readdirSync(r).filter((x) => x.startsWith('t-')), [])
})

test('届かなかったら、あなた待ちに戻す', () => {
  const r = root()
  const t = addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'reply', id: 'm' } }, r)
  const { entry } = appendEntry(t.id, { by: 'user', text: 'x' }, r)
  assert.equal(readTicket(t.id, r).status, 'agent')
  assert.equal(markDelivery(t.id, entry.seq, { state: 'failed', error: 'e' }, r).status, 'user')
})

test('形の違う届け先は、作るときに断る', () => {
  const r = root()
  assert.throws(() => addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'send', to: '3f2a-1' } }, r), /届け先/)
  assert.throws(() => addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'reply', id: 'a b' } }, r), /届け先/)
  addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'send', to: 'orca_session_id:3f2a-1' } }, r)
})

test('書き足しで断られたら、画像を写さない', () => {
  const r = root()
  const t = addTicket({ kind: 'read', title: 'Q', deliverTo: { kind: 'reply', id: 'm' } }, r)
  const png = join(r, 'a.png')
  writeFileSync(png, Buffer.from([0x89, 0x50, 0x4e, 0x47]))
  const txt = join(r, 'b.txt')
  writeFileSync(txt, 'x')
  assert.throws(() => appendEntry(t.id, { by: '窓口', images: [png, txt] }, r), /画像/)
  assert.throws(() => appendEntry(t.id, { by: '窓口', images: [png], status: 'bogus' }, r), /状態/)
  assert.equal(existsSync(join(r, t.id, 'files')), false)
})

test('開く先は形をそろえて控え、形の違うものは断る', () => {
  const r = root()
  const targets = [
    parseTarget('file', '/w/repo/src/a.ts#L10-L20'),
    parseTarget('file', '/w/repo/src/b.ts#L3'),
    parseTarget('image', '/w/repo/shot.png'),
    parseTarget('workspace', '/w/repo'),
    parseTarget('pr', 'o/r#12')
  ]
  const t = addTicket({ kind: 'read', title: 'Q', targets, deliverTo: { kind: 'reply', id: 'm' } }, r)
  assert.deepEqual(readTicket(t.id, r).targets, [
    { kind: 'file', path: '/w/repo/src/a.ts', startLine: 10, endLine: 20 },
    { kind: 'file', path: '/w/repo/src/b.ts', startLine: 3 },
    { kind: 'image', path: '/w/repo/shot.png' },
    { kind: 'workspace', path: '/w/repo' },
    { kind: 'pr', repo: 'o/r', number: 12, url: 'https://github.com/o/r/pull/12' }
  ])
  assert.throws(() => parseTarget('image', '/w/a.txt'), /画像/)
  assert.throws(() => parseTarget('image', '/w/a.png#L3'), /行の範囲/)
  assert.throws(() => parseTarget('pr', 'o/r/12'), /--pr/)
  assert.throws(() => parseTarget('file', '/w/a.ts#L5-L2'), /行の範囲/)
  assert.throws(() => checkTarget({ kind: 'file', path: 'rel/a.ts' }), /絶対パス/)
  assert.throws(() => checkTarget({ kind: 'file', path: '/w/../etc/passwd' }), /絶対パス/)
  assert.throws(() => checkTarget({ kind: 'url', path: '/w' }), /種類/)
  assert.throws(() => addTicket({ kind: 'read', title: 'Q', targets: [{ kind: 'pr', repo: 'o/r;x', number: 1 }], deliverTo: { kind: 'reply', id: 'm' } }, r), /PR/)
})

test('読み直しで、形の違う開く先とリンクを落とし、PR の URL を組み直す', () => {
  const t = sanitizeTicket({
    id: 't-20261130-000000',
    links: [{ url: 'https://example.com', label: 'ok' }, { url: 'file:///x.command', label: 'bad' }],
    targets: [
      { kind: 'pr', repo: 'o/r', number: 1, url: 'file:///Users/me/run.command' },
      { kind: 'image', path: '/w/repo/evil.html' },
      { kind: 'file', path: '/w/repo/../../home/x.html' },
      { kind: 'nope', path: '/w' },
      { kind: 'file', path: '/w/repo/a.ts', startLine: 2 }
    ]
  })
  assert.deepEqual(t.targets, [
    { kind: 'pr', repo: 'o/r', number: 1, url: 'https://github.com/o/r/pull/1' },
    { kind: 'file', path: '/w/repo/a.ts', startLine: 2 }
  ])
  assert.deepEqual(t.links, [{ url: 'https://example.com', label: 'ok' }])
  assert.equal(t.dropped, 4)
  assert.equal(sanitizeTicket({ links: [], targets: undefined }).dropped, undefined)
})
