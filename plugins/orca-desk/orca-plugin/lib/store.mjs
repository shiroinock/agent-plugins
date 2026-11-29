// 受け箱のチケットを、orca-desk の状態ディレクトリの下にファイルで置く。
// CLI(bin/inbox.mjs)とプラグインのワーカー(src/worker.ts)が、どちらもこれを使う。
// 依存は Node の標準だけ。
import { randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmdirSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { basename, extname, join, resolve } from 'node:path'

export const SCHEMA = 1
export const KINDS = ['decide', 'read', 'type', 'hand'] // 決める・読む・打つ・渡す
export const URGENCIES = ['now', 'today', 'later']
export const STATUSES = ['user', 'agent', 'done'] // あなた待ち・エージェント待ち・済み
const IMAGE_TYPES = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp' }
const MAX_IMAGE_BYTES = 5 * 1024 * 1024
const ID_RE = /^t-[0-9]{8}-[0-9a-f]{6}$/
/** 届け先の形。作るとき(addTicket)と届けるとき(ワーカー)の両方で確かめる。 */
export const TO_RE = /^(dispatch:ctx_[A-Za-z0-9_]+|orca_session_id:[0-9a-f-]+)$/
export const MSG_RE = /^[A-Za-z0-9_-]+$/

/** orca-desk の状態ディレクトリ。hook と同じ決め方。 */
export function stateDir(env = process.env) {
  if (env.ORCA_DESK_STATE) return resolve(env.ORCA_DESK_STATE)
  const xdg = env.XDG_STATE_HOME || join(homedir(), '.local', 'state')
  return join(xdg, 'orca-desk')
}

export function inboxDir(env = process.env) {
  return join(stateDir(env), 'inbox')
}

function ticketDir(root, id) {
  if (!ID_RE.test(id)) throw new Error(`チケットの id の形が違う: ${id}`)
  return join(root, id)
}

function now() {
  return new Date().toISOString()
}

function newId() {
  const d = new Date()
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
  return `t-${ymd}-${randomBytes(3).toString('hex')}`
}

/** mkdir を錠にして、1つのチケットの読み書きを1人ずつにする。 */
function withLock(dir, fn) {
  const lock = join(dir, '.lock')
  const until = Date.now() + 5000
  for (;;) {
    try {
      mkdirSync(lock)
      break
    } catch (e) {
      if (e.code !== 'EEXIST') throw e
      // 30 秒より古い錠は、落ちた書き手の残りと見て外す。
      try {
        if (Date.now() - statSync(lock).mtimeMs > 30000) rmdirSync(lock)
      } catch {}
      if (Date.now() > until) throw new Error(`チケットの錠が外れない: ${lock}`)
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50)
    }
  }
  try {
    return fn()
  } finally {
    try {
      rmdirSync(lock)
    } catch {}
  }
}

function writeJsonAtomic(file, value) {
  const tmp = `${file}.${process.pid}.${randomBytes(3).toString('hex')}.tmp`
  writeFileSync(tmp, JSON.stringify(value, null, 2) + '\n')
  renameSync(tmp, file)
}

function readTicketFile(dir) {
  return JSON.parse(readFileSync(join(dir, 'ticket.json'), 'utf8'))
}

/** 画像を写せるか確かめる(拡張子・大きさ・あるかどうか)。写す前に、まとめて流す。 */
function checkImage(src) {
  const ext = extname(src).toLowerCase()
  if (!IMAGE_TYPES[ext]) throw new Error(`画像は png・jpg・gif・webp だけ: ${src}`)
  const size = statSync(src).size
  if (size > MAX_IMAGE_BYTES) throw new Error(`画像が大きすぎる(5 MiB まで): ${src}`)
}

/** 画像をチケットのフォルダに写し、チケットからの相対パスを返す。元のパスは控えない。 */
function copyImage(dir, src) {
  checkImage(src)
  mkdirSync(join(dir, 'files'), { recursive: true })
  // imagePath が通す形にそろえる(使える字だけにし、`.` の続きは1つに縮める)。
  let name = basename(src).replace(/[^A-Za-z0-9._-]/g, '_').replace(/\.{2,}/g, '.')
  while (existsSync(join(dir, 'files', name))) name = `${randomBytes(2).toString('hex')}-${name}`
  copyFileSync(src, join(dir, 'files', name))
  return `files/${name}`
}

/** リンクは http(s): と mailto: だけ(shell.openExternal が開くもの)。 */
export function isSafeLink(l) {
  return typeof l?.url === 'string' && /^(https?:|mailto:)/.test(l.url)
}

/**
 * 読んだチケットの、開く・押すものを確かめ直す。ticket.json は同じユーザーのエージェントが直接書けるので、
 * 作るとき(addTicket)の確かめだけに頼らない。通らない開く先とリンクは落とす(落とした数は dropped に)。
 */
export function sanitizeTicket(t) {
  let dropped = 0
  const targets = []
  for (const g of Array.isArray(t.targets) ? t.targets : []) {
    try {
      targets.push(checkTarget(g))
    } catch {
      dropped++
    }
  }
  const links = (Array.isArray(t.links) ? t.links : []).filter((l) => isSafeLink(l) || (dropped++, false))
  return { ...t, targets, links, ...(dropped ? { dropped } : {}) }
}

export const TARGET_KINDS = ['file', 'image', 'workspace', 'pr']
const PR_RE = /^([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)#([1-9][0-9]*)$/

/**
 * 「何をどこで開くか」を確かめて形をそろえる。チケットは開く先を指すだけで、中身を写さない。
 * - file:`{kind, path, startLine?, endLine?}`。path は絶対パス(どの worktree のものかは、ワーカーが開くときに決める)
 * - image:`{kind, path}`。絶対パス。Orca の画像のタブか、ブラウザのタブ(描き込み)で開く
 * - workspace:`{kind, path}`。worktree かフォルダの絶対パス
 * - pr:`{kind, repo: "owner/repo", number, url}`
 */
export function checkTarget(t) {
  if (!t || !TARGET_KINDS.includes(t.kind)) throw new Error(`開く先の種類は ${TARGET_KINDS.join('・')} のどれか: ${t?.kind}`)
  const label = typeof t.label === 'string' && t.label ? { label: t.label } : {}
  if (t.kind === 'pr') {
    const m = PR_RE.exec(`${t.repo}#${t.number}`)
    if (!m) throw new Error(`PR は owner/repo#番号: ${t.repo}#${t.number}`)
    return { kind: 'pr', repo: `${m[1]}/${m[2]}`, number: Number(m[3]), url: `https://github.com/${m[1]}/${m[2]}/pull/${m[3]}`, ...label }
  }
  if (typeof t.path !== 'string' || !t.path.startsWith('/') || resolve(t.path) !== t.path) throw new Error(`開く先は正規化した絶対パス: ${t.path}`)
  if (t.kind === 'image' && !IMAGE_TYPES[extname(t.path).toLowerCase()]) throw new Error(`画像は png・jpg・gif・webp だけ: ${t.path}`)
  const out = { kind: t.kind, path: t.path, ...label }
  if (t.kind === 'file' && t.startLine !== undefined) {
    const a = Number(t.startLine)
    const b = t.endLine === undefined ? a : Number(t.endLine)
    if (!Number.isInteger(a) || !Number.isInteger(b) || a < 1 || b < a) throw new Error(`行の範囲の形が違う: ${t.startLine}-${t.endLine}`)
    out.startLine = a
    if (b !== a) out.endLine = b
  }
  return out
}

/** CLI の書き方を開く先にする:`/path#L10-L20`・`/path#L10`・`owner/repo#12`。 */
export function parseTarget(kind, s) {
  if (kind === 'pr') {
    const m = PR_RE.exec(s ?? '')
    if (!m) throw new Error(`--pr は owner/repo#番号: ${s}`)
    return checkTarget({ kind, repo: `${m[1]}/${m[2]}`, number: m[3] })
  }
  const m = /^(.*?)(?:#L([0-9]+)(?:-L?([0-9]+))?)?$/.exec(s ?? '')
  if (kind !== 'file' && m[2]) throw new Error(`行の範囲はファイルだけ: ${s}`)
  return checkTarget({ kind, path: resolve(m[1]), startLine: m[2], endLine: m[3] })
}

/** 届け先の形を確かめる。deliverTo はあとから変えられないので、作るときに断る。 */
export function checkDeliverTo(d) {
  const ok = d?.kind === 'reply' ? MSG_RE.test(d.id ?? '') : d?.kind === 'send' && TO_RE.test(d.to ?? '')
  if (!ok) throw new Error(`届け先の形が違う(dispatch:ctx_…・orca_session_id:…・message id): ${JSON.stringify(d)}`)
}

function checkOne(value, allowed, what) {
  if (!allowed.includes(value)) throw new Error(`${what} は ${allowed.join('・')} のどれか: ${value}`)
}

/**
 * チケットを足す。
 * @param {object} input { kind, urgency, title, body, images: [path], links: [{url,label}], choices: [{id,label}], origin, deliverTo, by }
 */
export function addTicket(input, root = inboxDir()) {
  checkOne(input.kind, KINDS, '種類')
  checkOne(input.urgency ?? 'today', URGENCIES, '急ぎ')
  if (!input.title) throw new Error('title が要る')
  checkDeliverTo(input.deliverTo)
  for (const l of input.links ?? []) if (!isSafeLink(l)) throw new Error(`リンクは http(s): か mailto: だけ: ${l?.url}`)
  const targets = (input.targets ?? []).map(checkTarget)
  // 確かめてから作る(画像で断られて ticket.json の無いフォルダが残らないように)。
  for (const p of input.images ?? []) checkImage(p)
  mkdirSync(root, { recursive: true })
  const id = newId()
  const dir = ticketDir(root, id)
  mkdirSync(dir)
  const at = now()
  const ticket = {
    schema: SCHEMA,
    id,
    kind: input.kind,
    urgency: input.urgency ?? 'today',
    title: input.title,
    body: input.body ?? '',
    images: (input.images ?? []).map((p) => ({ file: copyImage(dir, p), alt: basename(p) })),
    links: input.links ?? [],
    targets,
    choices: input.choices ?? [],
    status: 'user',
    createdAt: at,
    updatedAt: at,
    origin: input.origin ?? {},
    deliverTo: input.deliverTo,
    thread: [{ seq: 1, at, by: input.by ?? 'desk', role: 'opener', text: input.title }]
  }
  writeJsonAtomic(join(dir, 'ticket.json'), ticket)
  return ticket
}

export function readTicket(id, root = inboxDir()) {
  return readTicketFile(ticketDir(root, id))
}

export function listTickets(root = inboxDir()) {
  if (!existsSync(root)) return []
  const out = []
  for (const name of readdirSync(root)) {
    if (!ID_RE.test(name)) continue
    try {
      out.push(readTicketFile(join(root, name)))
    } catch {}
  }
  const rank = { now: 0, today: 1, later: 2 }
  return out.sort((a, b) => rank[a.urgency] - rank[b.urgency] || a.createdAt.localeCompare(b.createdAt))
}

/**
 * やり取りを書き足す。by が 'user' なら状態を agent(エージェント待ち)に、
 * それ以外(エージェント・窓口)なら user(あなた待ち)にする。status を渡せばそれを使う。
 */
export function appendEntry(id, entry, root = inboxDir()) {
  const dir = ticketDir(root, id)
  return withLock(dir, () => {
    const t = readTicketFile(dir)
    if (t.status === 'done') throw new Error(`チケットは済み: ${id}`)
    if (entry.choice && !t.choices.some((c) => c.id === entry.choice)) throw new Error(`選択肢に無い: ${entry.choice}`)
    // 確かめてから写す(断られたときに、どこからも指されない画像を files/ に残さない)。
    const status = entry.status ?? (entry.by === 'user' ? 'agent' : 'user')
    checkOne(status, STATUSES, '状態')
    for (const p of entry.images ?? []) checkImage(p)
    const at = now()
    const e = {
      seq: t.thread.length + 1,
      at,
      by: entry.by,
      text: entry.text ?? '',
      ...(entry.choice ? { choice: entry.choice } : {}),
      ...(entry.images?.length ? { images: entry.images.map((p) => ({ file: copyImage(dir, p), alt: basename(p) })) } : {}),
      ...(entry.by === 'user' ? { delivery: { state: 'pending' } } : {})
    }
    t.thread.push(e)
    t.status = status
    t.updatedAt = at
    writeJsonAtomic(join(dir, 'ticket.json'), t)
    return { ticket: t, entry: e }
  })
}

/**
 * ユーザーの書き込みを、届け先に渡せたか(渡せなかったか)を控える。
 * 届かなかったら、エージェント待ちを「あなた待ち」に戻す(受け取った人がいないので、返事は来ない)。
 */
export function markDelivery(id, seq, delivery, root = inboxDir()) {
  const dir = ticketDir(root, id)
  return withLock(dir, () => {
    const t = readTicketFile(dir)
    const e = t.thread.find((x) => x.seq === seq)
    if (!e) throw new Error(`やり取りの ${seq} が無い: ${id}`)
    e.delivery = { ...delivery, at: now() }
    if (delivery.state === 'failed' && t.status === 'agent') t.status = 'user'
    t.updatedAt = e.delivery.at
    writeJsonAtomic(join(dir, 'ticket.json'), t)
    return t
  })
}

export function closeTicket(id, by, text, root = inboxDir()) {
  return appendEntry(id, { by, text: text ?? '済み', status: 'done' }, root).ticket
}

/** チケットの画像の絶対パス。チケットのフォルダの files/ の中だけを返す。 */
export function imagePath(id, file, root = inboxDir()) {
  // 拡張子も確かめる。ticket.json と files/ は同じユーザーのエージェントが直接書けるので、画像でないものを OS に開かせない。
  if (!/^files\/[A-Za-z0-9._-]+$/.test(file) || file.includes('..') || !IMAGE_TYPES[extname(file).toLowerCase()]) throw new Error(`画像のパスの形が違う: ${file}`)
  const p = join(ticketDir(root, id), file)
  // ふつうのファイルだけを通す。copyImage は中身を写すのでリンクは生まれない。リンクは files/ の外を指せるので断る。
  if (!lstatSync(p).isFile()) throw new Error(`画像のパスの形が違う: ${file}`)
  return p
}

/** チケットの画像を data: URL にする(パネルは手元のファイルを読めないため)。 */
export function imageDataUrl(id, file, root = inboxDir()) {
  const type = IMAGE_TYPES[extname(file).toLowerCase()]
  return `data:${type};base64,${readFileSync(imagePath(id, file, root)).toString('base64')}`
}
