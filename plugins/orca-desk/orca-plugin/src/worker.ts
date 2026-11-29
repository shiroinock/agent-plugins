// 受け箱のワーカー。チケットのファイルを読み、パネルに渡し、ユーザーの答えを届け先に送る。
// 下の帯の数と、デスクトップの通知もここで出す(statusBarItems があるので、有効な間は動き続ける)。
import { execFile } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, statSync, watch, writeFileSync, type FSWatcher } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { OrcaWorkerApi } from 'orca/worker'
import { appendEntry, imageDataUrl, imagePath, inboxDir, listTickets, markDelivery, readTicket } from '../lib/store.mjs'
import type { Entry, Ticket } from './protocol'

/** パネルの1回の描画は 512 KiB まで。大きい画像は出さずに名前だけにする。 */
const INLINE_IMAGE_BYTES = 300 * 1024
/** panel.tsx の INLINE_IMAGES と同じ値にする。 */
const INLINE_IMAGES = false
const NOTIFIED = 'notified'
const CLI = fileURLToPath(new URL('../bin/inbox.mjs', import.meta.url))

async function orcaCli(orca: OrcaWorkerApi): Promise<string> {
  const set = await orca.settings.get('orcaCli')
  if (typeof set === 'string' && set) return set
  return process.env.ORCA_CLI_COMMAND || 'orca'
}

function run(file: string, args: string[]): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    // シェルを通さない。件名・本文にチケットの文字列が入っても、コマンドは崩れない。
    execFile(file, args, { timeout: 30000 }, (err, stdout, stderr) => {
      const code = err ? (typeof err.code === 'number' ? err.code : 1) : 0
      resolve({ code, stdout: String(stdout), stderr: String(stderr || (err && !stderr ? err.message : '')) })
    })
  })
}

function deliveryBody(t: Ticket, e: Entry): string {
  const choice = e.choice ? t.choices.find((c) => c.id === e.choice)?.label ?? e.choice : null
  return [
    `受け箱のチケット ${t.id}「${t.title}」に、ユーザーが書いた(やり取りの ${e.seq})。`,
    choice ? `選んだもの: ${choice}(${e.choice})` : null,
    e.text ? `書いたこと:\n${e.text}` : null,
    '',
    `チケットを読む: node ${CLI} show ${t.id}`,
    `返事をチケットに戻す: node ${CLI} say ${t.id} --by <名前> --text "…"(済んだら close)`
  ]
    .filter((x) => x !== null)
    .join('\n')
}

const TO_RE = /^(dispatch:ctx_[A-Za-z0-9_]+|orca_session_id:[0-9a-f-]+)$/
const MSG_RE = /^[A-Za-z0-9_-]+$/

/** シェルの単一引用符で包む。 */
function shq(s: string): string {
  return `'${s.replace(/'/g, `'\\''`)}'`
}

/** 届けるのに端末を開くワークスペース。<inbox>/config.json の deliveryWorkspace(パス)、無ければいまのワークスペース。 */
async function deliveryWorkspace(orca: OrcaWorkerApi): Promise<string> {
  let path: string | undefined
  try {
    path = JSON.parse(readFileSync(join(inboxDir(), 'config.json'), 'utf8')).deliveryWorkspace
  } catch {}
  if (path) {
    const { workspaces } = await orca.host.call('workspace.list')
    const w = workspaces.find((x) => x.path === path && (x.hostId === 'local' || x.hostId === null))
    if (!w) throw new Error(`届けに使うワークスペースが Orca に無い: ${path}`)
    return w.id
  }
  const ctx = await orca.host.call('workspace.readContext')
  if (!ctx?.workspaceId) throw new Error('届けに使うワークスペースが決まらない(config.json の deliveryWorkspace を書く)')
  return ctx.workspaceId
}

async function waitFile(file: string, ms: number): Promise<string | null> {
  const until = Date.now() + ms
  while (Date.now() < until) {
    // echo が書き終わる前の空のファイルを読まない。
    const text = existsSync(file) ? readFileSync(file, 'utf8') : ''
    if (text.endsWith('\n')) return text
    await new Promise((r) => setTimeout(r, 250))
  }
  return null
}

/**
 * ユーザーの書き込みを、チケットの届け先に送る。送れたかをチケットに控える。
 * `orca orchestration send` は送り手の端末(ORCA_TERMINAL_HANDLE)が要るので、ワーカーの子プロセスからは流せない
 * (no_active_sender_terminal)。terminal.create で端末を開き、その中で流す。本文はファイルで渡し、
 * シェルに入るのは形を確かめた届け先とパスだけにする。
 */
async function deliver(orca: OrcaWorkerApi, t: Ticket, e: Entry): Promise<Ticket> {
  const fail = (error: string) => markDelivery(t.id, e.seq, { state: 'failed', error: error.slice(0, 500) })
  const dest = t.deliverTo.kind === 'reply' ? t.deliverTo.id : t.deliverTo.to
  if (t.deliverTo.kind === 'reply' ? !MSG_RE.test(dest) : !TO_RE.test(dest)) return fail(`届け先の形が違う: ${dest}`)
  let terminalId: string | undefined
  // 前準備も try の中に置き、どこで投げても fail() を通す(「届け中」のまま残さない)。
  try {
    const out = join(inboxDir(), t.id, 'out')
    mkdirSync(out, { recursive: true })
    const base = join(out, `${e.seq}-${Date.now()}`)
    writeFileSync(`${base}.body`, deliveryBody(t, e))
    const cli = await orcaCli(orca)
    const cmd =
      t.deliverTo.kind === 'reply'
        ? [cli, 'orchestration', 'reply', '--id', dest, '--body-file', `${base}.body`, '--json']
        : [cli, 'orchestration', 'send', '--to', dest, '--type', 'status', '--subject', `受け箱: ${t.id}`, '--body-file', `${base}.body`, '--json']
    const line = `${cmd.map(shq).join(' ')} > ${shq(`${base}.out`)} 2>&1; echo $? > ${shq(`${base}.code`)}; exit`
    const workspaceId = await deliveryWorkspace(orca)
    terminalId = (await orca.host.call('terminal.create', { workspaceId, title: `受け箱 ${t.id}`, command: line })).terminalId
    const code = await waitFile(`${base}.code`, 30000)
    const text = existsSync(`${base}.out`) ? readFileSync(`${base}.out`, 'utf8') : ''
    orca.log(`deliver ${t.id}#${e.seq} -> ${dest}: exit ${code?.trim() ?? 'timeout'}`)
    if (code?.trim() !== '0') return fail(code === null ? '30 秒で終わらなかった' : text)
    let messageId: string | undefined
    try {
      const r = JSON.parse(text)?.result
      messageId = r?.message?.id ?? r?.messageId ?? r?.id
    } catch {}
    return markDelivery(t.id, e.seq, { state: 'sent', ...(messageId ? { messageId } : {}) })
  } catch (err) {
    return fail(String((err as Error).message ?? err))
  } finally {
    if (terminalId) void orca.host.call('terminal.close', { terminalId }).catch(() => {})
  }
}

function withImages(t: Ticket): Ticket {
  // パネルが画像を描かない間(panel.tsx の INLINE_IMAGES が false)は、使わない base64 を送らない。
  if (!INLINE_IMAGES) return t
  const inline = (img: { file: string; alt: string }) => {
    try {
      if (statSync(imagePath(t.id, img.file)).size > INLINE_IMAGE_BYTES) return img
      return { ...img, src: imageDataUrl(t.id, img.file) }
    } catch {
      return img
    }
  }
  return { ...t, images: t.images.map(inline), thread: t.thread.map((e) => (e.images ? { ...e, images: e.images.map(inline) } : e)) }
}

export default function activate(orca: OrcaWorkerApi): void {
  const dir = inboxDir()
  let watcher: FSWatcher | undefined
  let timer: ReturnType<typeof setTimeout> | undefined

  async function refresh(): Promise<void> {
    const tickets = listTickets() as Ticket[]
    const waiting = tickets.filter((t) => t.status === 'user')
    await orca.host.call('statusBar.update', {
      id: 'inbox-count',
      text: `受け箱 ${waiting.length}`,
      tone: waiting.some((t) => t.urgency === 'now') ? 'warning' : waiting.length ? 'accent' : 'neutral',
      tooltip: waiting.length ? `あなた待ち ${waiting.length} 件` : 'あなた待ちのチケットは無い'
    })
    // あなた待ちになった「やり取りの番号」ごとに1回だけ知らせる(同じチケットでも、新しい返事なら知らせる)。
    const seen = ((await orca.storage.get(NOTIFIED)) as Record<string, number> | null) ?? {}
    const next: Record<string, number> = {}
    for (const t of waiting) {
      const last = t.thread.length
      next[t.id] = last
      if (seen[t.id] !== last) {
        void orca.host
          .call('notifications.show', { title: `受け箱${t.urgency === 'now' ? '(急ぎ)' : ''}`, body: t.title })
          .catch(() => {})
      }
    }
    await orca.storage.set(NOTIFIED, next)
    orca.panels.post('inbox.changed', { waiting: waiting.length })
  }

  function schedule(): void {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => void refresh().catch((e) => orca.log(`refresh: ${e}`)), 300)
  }

  mkdirSync(dir, { recursive: true })
  if (existsSync(dir)) watcher = watch(dir, { recursive: true }, schedule)
  schedule()

  orca.panels.handle('inbox.list', async () => ({
    dir,
    tickets: (listTickets() as Ticket[]).map(({ id, kind, urgency, title, status, updatedAt }) => ({ id, kind, urgency, title, status, updatedAt }))
  }))

  orca.panels.handle('inbox.get', async ({ id }) => withImages(readTicket(id) as Ticket))

  orca.panels.handle('inbox.openImage', async ({ id, file }) => {
    // パスはチケットのフォルダの中だけ(imagePath が形を確かめる)。macOS は open、ほかは xdg-open を PATH から。
    const r = await run(process.platform === 'darwin' ? 'open' : 'xdg-open', [imagePath(id, file)])
    return { opened: r.code === 0 }
  })

  orca.panels.handle('inbox.answer', async ({ id, choice, text }) => {
    const { ticket, entry } = appendEntry(id, { by: 'user', choice, text }) as { ticket: Ticket; entry: Entry }
    const after = await deliver(orca, ticket, entry)
    return withImages(after)
  })

  // deactivate の代わりに、プロセスの終わりで見張りを止める。
  process.once('beforeExit', () => watcher?.close())
}
