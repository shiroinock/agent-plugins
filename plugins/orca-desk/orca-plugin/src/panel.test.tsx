// パネルが worker に渡す入力。Orca は plugin.request の入力を JSON の値として確かめ、
// 値が undefined の鍵があると「input: Invalid input」で断る(試しの mockHost は断らないので、ここで見る)。
import { afterEach, assert, mount, mockHost, test, type TestPanel } from 'orca/testing'
import * as panelModule from './panel'
import { ticket, withTargets } from './fixtures'
import type { Ticket } from './protocol'

let panel: TestPanel | undefined
afterEach(() => panel?.unmount())

/** undefined の値を持つ鍵の場所。JSON の値なら空。 */
function undefinedKeys(v: unknown, at = 'input'): string[] {
  // 入力そのものが無い(inbox.list)のはよい。中の鍵だけを見る。
  if (v === undefined) return at === 'input' ? [] : [at]
  if (Array.isArray(v)) return v.flatMap((x, i) => undefinedKeys(x, `${at}[${i}]`))
  if (v && typeof v === 'object') return Object.entries(v).flatMap(([k, x]) => undefinedKeys(x, `${at}.${k}`))
  return []
}

function setup(t: Ticket) {
  const inputs: { name: string; input: unknown }[] = []
  const rec =
    <T,>(name: string, out: T) =>
    (input: unknown) => {
      inputs.push({ name, input })
      return out
    }
  const host = mockHost({
    requests: {
      'inbox.list': rec('inbox.list', { tickets: [t], dir: '/x' }),
      'inbox.get': rec('inbox.get', t),
      'inbox.openTarget': rec('inbox.openTarget', { opened: true as const, workspace: '/w/repo' }),
      'inbox.answer': rec('inbox.answer', t)
    }
  })
  return { host, inputs }
}

test('開くボタンは、mode を決めないとき鍵ごと入れない', async () => {
  const { host, inputs } = setup(withTargets)
  panel = await mount(panelModule, { host, persisted: { plugin: { selected: withTargets.id } } })
  await panel.press({ role: 'button', text: /ファイル/ })
  await panel.press({ role: 'button', text: /画像/ })
  await panel.press({ role: 'button', text: 'ブラウザで開く' })
  await panel.press({ role: 'button', text: /ワークスペース/ })
  const opens = inputs.filter((x) => x.name === 'inbox.openTarget').map((x) => x.input)
  assert.deepEqual(opens, [
    { id: withTargets.id, index: 0 },
    { id: withTargets.id, index: 1 },
    { id: withTargets.id, index: 1, mode: 'browser' },
    { id: withTargets.id, index: 2 }
  ])
  assert.deepEqual(inputs.flatMap((x) => undefinedKeys(x.input)), [])
  assert.deepEqual(panel.errors, [])
})

test('答えは、選択肢だけ・書いたことだけのとき、無い方を鍵ごと入れない', async () => {
  const { host, inputs } = setup(ticket)
  panel = await mount(panelModule, { host, persisted: { plugin: { selected: ticket.id } } })
  await panel.press({ role: 'button', text: 'draft で出す' })
  await panel.type({ label: 'コメント・追加の頼みごと' }, '急ぎで')
  await panel.press({ role: 'button', text: /送る/ })
  const answers = inputs.filter((x) => x.name === 'inbox.answer').map((x) => x.input)
  assert.deepEqual(answers, [
    { id: ticket.id, choice: 'draft' },
    { id: ticket.id, text: '急ぎで' }
  ])
  assert.deepEqual(inputs.flatMap((x) => undefinedKeys(x.input)), [])
  assert.deepEqual(panel.errors, [])
})
