import assert from 'node:assert/strict'
import { mkdtempSync, readdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { addTicket, appendEntry, closeTicket, imageDataUrl, listTickets, markDelivery, readTicket } from '../lib/store.mjs'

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
