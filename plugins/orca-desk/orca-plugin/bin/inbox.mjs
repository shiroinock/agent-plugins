#!/usr/bin/env node
// 受け箱の書き込みの口。窓口・束ね役・エージェントがチケットを足す・書き足す・閉じる・読む。
//
//   inbox add   --kind decide --urgency now --title "…" [--body-file f.md] [--image a.png]...
//               [--link URL[ ラベル]]... [--choice id=ラベル]...
//               [--open-file /abs/path[#L10[-L20]]]... [--open-image /abs/a.png]... [--open-workspace /abs/dir]...
//               [--pr owner/repo#12]...
//               --deliver-to dispatch:ctx_<id>|reply:<msg_id>|session:<orca_session_id:…> --by <名前>(例:窓口)
//               [--run <run>] [--dispatch <id>] [--task <id>] [--message <id>]
//   inbox say   <id> --by <名前> --text "…" [--image a.png]... [--status user|agent|done]
//   inbox close <id> --by <名前> [--text "…"]
//   inbox list  [--status user|agent|done] [--json]
//   inbox show  <id>
//
// 状態ディレクトリは $ORCA_DESK_STATE、無ければ $XDG_STATE_HOME/orca-desk(既定 ~/.local/state/orca-desk)。
// 'user' という名前では書けない(ユーザーの書き込みはパネルからだけ。設計の「承認」の節)。
import { readFileSync } from 'node:fs'
import { parseArgs } from 'node:util'
import { addTicket, appendEntry, closeTicket, listTickets, parseTarget, readTicket } from '../lib/store.mjs'

const [cmd, ...rest] = process.argv.slice(2)

function opts(spec) {
  return parseArgs({ args: rest, options: spec, allowPositionals: true })
}

function writer(by) {
  if (!by) throw new Error('--by <名前> が要る(例:窓口、束ね役、task_…)')
  if (by === 'user') throw new Error("'user' としては書けない。ユーザーの書き込みはパネルからだけ")
  return by
}

function deliverTo(s) {
  const m = /^(dispatch|reply|session):(.+)$/.exec(s ?? '')
  if (!m) throw new Error('--deliver-to は dispatch:ctx_<id>・reply:<message id>・session:<orca_session_id:…> のどれか')
  if (m[1] === 'reply') return { kind: 'reply', id: m[2] }
  return { kind: 'send', to: m[1] === 'dispatch' ? `dispatch:${m[2]}` : m[2] }
}

function main() {
  switch (cmd) {
    case 'add': {
      const { values } = opts({
        kind: { type: 'string' },
        urgency: { type: 'string' },
        title: { type: 'string' },
        body: { type: 'string' },
        'body-file': { type: 'string' },
        image: { type: 'string', multiple: true },
        link: { type: 'string', multiple: true },
        choice: { type: 'string', multiple: true },
        'open-file': { type: 'string', multiple: true },
        'open-image': { type: 'string', multiple: true },
        'open-workspace': { type: 'string', multiple: true },
        pr: { type: 'string', multiple: true },
        'deliver-to': { type: 'string' },
        run: { type: 'string' },
        dispatch: { type: 'string' },
        task: { type: 'string' },
        message: { type: 'string' },
        by: { type: 'string' }
      })
      const t = addTicket({
        kind: values.kind,
        urgency: values.urgency,
        title: values.title,
        body: values['body-file'] ? readFileSync(values['body-file'], 'utf8') : values.body,
        images: values.image,
        links: (values.link ?? []).map((s) => {
          const [url, ...label] = s.split(' ')
          return { url, label: label.join(' ') || url }
        }),
        choices: (values.choice ?? []).map((s) => {
          const i = s.indexOf('=')
          return i < 0 ? { id: s, label: s } : { id: s.slice(0, i), label: s.slice(i + 1) }
        }),
        targets: [
          ...(values['open-file'] ?? []).map((x) => parseTarget('file', x)),
          ...(values['open-image'] ?? []).map((x) => parseTarget('image', x)),
          ...(values['open-workspace'] ?? []).map((x) => parseTarget('workspace', x)),
          ...(values.pr ?? []).map((x) => parseTarget('pr', x))
        ],
        deliverTo: deliverTo(values['deliver-to']),
        origin: { run: values.run, dispatch: values.dispatch, taskId: values.task, messageId: values.message },
        by: writer(values.by)
      })
      console.log(t.id)
      return
    }
    case 'say': {
      const { values, positionals } = opts({
        by: { type: 'string' },
        text: { type: 'string' },
        image: { type: 'string', multiple: true },
        status: { type: 'string' }
      })
      const { entry } = appendEntry(positionals[0], { by: writer(values.by), text: values.text, images: values.image, status: values.status })
      console.log(entry.seq)
      return
    }
    case 'close': {
      const { values, positionals } = opts({ by: { type: 'string' }, text: { type: 'string' } })
      closeTicket(positionals[0], writer(values.by), values.text)
      return
    }
    case 'list': {
      const { values } = opts({ status: { type: 'string' }, json: { type: 'boolean' } })
      const ts = listTickets().filter((t) => !values.status || t.status === values.status)
      if (values.json) console.log(JSON.stringify(ts, null, 2))
      else for (const t of ts) console.log(`${t.id}\t${t.status}\t${t.urgency}\t${t.kind}\t${t.title}`)
      return
    }
    case 'show': {
      const { positionals } = opts({})
      console.log(JSON.stringify(readTicket(positionals[0]), null, 2))
      return
    }
    default:
      console.error('使い方: inbox add|say|close|list|show …(ファイルの頭の注を見る)')
      process.exit(2)
  }
}

try {
  main()
} catch (e) {
  console.error(`inbox: ${e.message}`)
  process.exit(1)
}
