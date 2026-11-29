// 受け箱のパネル。一覧と、選んだチケットの糸(やり取り)と、答えの欄。
import {
  atom,
  Badge,
  Box,
  Button,
  Callout,
  EmptyState,
  Heading,
  Image,
  Link,
  List,
  ListItem,
  Markdown,
  plugin,
  read,
  RelativeTime,
  Row,
  set,
  shell,
  Stack,
  Text,
  Textarea,
  ui,
  type Atom,
  type PanelContext
} from 'orca'
import { INLINE_IMAGES, type Entry, type Kind, type Status, type Summary, type Target, type Ticket, type Urgency } from './protocol'

const KIND: Record<Kind, string> = { decide: '決める', read: '読む', type: '打つ', hand: '渡す' }
const URGENCY: Record<Urgency, { label: string; tone: 'danger' | 'warning' | 'neutral' }> = {
  now: { label: '急ぎ', tone: 'danger' },
  today: { label: '今日', tone: 'warning' },
  later: { label: 'あとで', tone: 'neutral' }
}
const STATUS: Record<Status, { label: string; tone: 'accent' | 'neutral' | 'success' }> = {
  user: { label: 'あなた待ち', tone: 'accent' },
  agent: { label: 'エージェント待ち', tone: 'neutral' },
  done: { label: '済み', tone: 'success' }
}

const tickets = atom<Summary[] | null>(null)
const selected = atom('selected', '', { persist: 'plugin' })
const current = atom<Ticket | null>(null)
/** 書きかけは、どのチケットのものかと組で持つ。開いているチケットのものだけを読む。 */
const draft = atom<{ id: string; text: string }>('draft', { id: '', text: '' })
const busy = atom(false)
const error = atom<string | null>(null)

/** 画像。パネルに出せない間(INLINE_IMAGES が false)は、ワーカーに開いてもらうボタンにする。 */
function Picture({ id, img, size }: { id: string; img: { file: string; alt: string; src?: string }; size: 'md' | 'full' }) {
  if (INLINE_IMAGES && img.src && ui.has('Image')) return <Image src={img.src} alt={img.alt} size={size} rounded />
  return (
    <Button variant="outline" size="sm" icon="file" onPress={() => tryOpen(() => plugin.request('inbox.openImage', { id, file: img.file }))}>
      画像を開く: {img.alt}
    </Button>
  )
}

/** 中身が同じなら set しない(読み直しのたびに描き直してちらつかせない)。 */
function setIfChanged<T>(a: Atom<T>, value: T): void {
  if (JSON.stringify(read(a)) !== JSON.stringify(value)) set(a, value)
}

async function loadList(): Promise<void> {
  const r = await plugin.request('inbox.list')
  setIfChanged(tickets, r.tickets)
}

async function open(id: string): Promise<void> {
  // エラーの表示を消すのは、選ぶものが変わったときだけ(読み直しでは消さない)。
  if (id !== read(selected)) set(error, null)
  set(selected, id)
  const t = id ? await plugin.request('inbox.get', { id }) : null
  showIfSelected(t, id)
}

/** 返ってきたチケットは、いま選んでいるものと同じときだけ出す(前後して返っても、出すものと選んだものがずれない)。 */
function showIfSelected(t: Ticket | null, id: string): void {
  if (read(selected) === id) setIfChanged(current, t)
}

function draftFor(id: string): string {
  const d = read(draft)
  return d.id === id ? d.text : ''
}

/**
 * plugin.request の入力は JSON の値だけ。値が undefined の鍵があると、Orca は「input: Invalid input」で断る。
 * 無いものは鍵ごと入れない。
 */
function answerInput(id: string, choice: string | undefined, text: string): { id: string; choice?: string; text?: string } {
  return { id, ...(choice ? { choice } : {}), ...(text ? { text } : {}) }
}

function openTargetInput(id: string, index: number, mode?: 'tab' | 'browser'): { id: string; index: number; mode?: 'tab' | 'browser' } {
  return { id, index, ...(mode ? { mode } : {}) }
}

async function answer(choice?: string): Promise<void> {
  const t = read(current)
  if (!t) return
  const text = draftFor(t.id).trim()
  if (!choice && !text) return
  set(busy, true)
  set(error, null)
  try {
    const after = await plugin.request('inbox.answer', answerInput(t.id, choice, text), { timeoutMs: 60000 })
    if (read(draft).id === t.id) set(draft, { id: '', text: '' })
    showIfSelected(after, t.id)
    await loadList()
  } catch (e) {
    set(error, String((e as Error).message ?? e))
  } finally {
    set(busy, false)
  }
}

export function setup(ctx: PanelContext): void {
  ctx.subscriptions.push(
    plugin.on('inbox.changed', () => {
      void loadList()
      const id = read(selected)
      if (id) void open(id)
    })
  )
  // 何も選んでいなければ、いちばん上のあなた待ちを開く(一覧は急ぎの順)。
  void loadList().then(() => {
    const id = read(selected) || read(tickets)?.find((x) => x.status === 'user')?.id
    return id ? open(id) : undefined
  })
}

/** 開くボタンの失敗も、答えの失敗と同じ欄に出す(黙って何もしないボタンにしない)。 */
async function tryOpen(fn: () => Promise<unknown>): Promise<void> {
  set(error, null)
  try {
    await fn()
  } catch (e) {
    set(error, String((e as Error).message ?? e))
  }
}

function openAt(id: string, index: number, mode?: 'tab' | 'browser'): Promise<void> {
  return tryOpen(() => plugin.request('inbox.openTarget', openTargetInput(id, index, mode)))
}

function baseName(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1) || path
}

function targetLabel(g: Target): string {
  if (g.label) return g.label
  if (g.kind === 'pr') return `${g.repo}#${g.number}`
  if (g.kind === 'file' && g.startLine) return `${baseName(g.path)}:${g.startLine}${g.endLine ? `–${g.endLine}` : ''}`
  return baseName(g.path)
}

/** 開く先のボタン。中身はパネルに出さず、Orca のタブで開いて、そこでコメントしてもらう。 */
function Targets({ t }: { t: Ticket }) {
  const targets = t.targets ?? []
  if (!targets.length && !t.dropped) return null
  return (
    <Stack gap="xs">
      <Text weight="semibold" size="sm">
        開いて見る
      </Text>
      {targets.map((g, i) =>
        g.kind === 'pr' ? (
          <Link onPress={() => void shell.openExternal(g.url)}>PR {targetLabel(g)}</Link>
        ) : (
          <Row gap="xs" wrap>
            <Button variant="outline" size="sm" icon={g.kind === 'workspace' ? 'folder' : 'file'} onPress={() => openAt(t.id, i)}>
              {g.kind === 'workspace' ? 'ワークスペース' : g.kind === 'image' ? '画像' : 'ファイル'}: {targetLabel(g)}
            </Button>
            {g.kind === 'image' ? (
              <Button variant="outline" size="sm" icon="globe" onPress={() => openAt(t.id, i, 'browser')}>
                ブラウザで開く
              </Button>
            ) : null}
          </Row>
        )
      )}
      {t.dropped ? (
        <Text size="xs" tone="danger">
          形の違う開く先・リンクを {t.dropped} 件、出さずに落とした
        </Text>
      ) : null}
      <Text muted size="xs">
        ファイルの行コメントやブラウザの注釈は、開いた先で付けて「Send notes」で送る。そのワークスペースのエージェントに直接届く。選択肢の答えとコメントの欄は窓口に届く。画像に描き込むときは、ブラウザで開いて、注釈の道具で描き込みを選ぶ。
      </Text>
    </Stack>
  )
}

function deliveryText(e: Entry): string | null {
  if (!e.delivery) return null
  if (e.delivery.state === 'sent') return '届けた'
  if (e.delivery.state === 'failed') return `届かなかった: ${e.delivery.error ?? ''}`
  return '届け中'
}

function Thread({ t }: { t: Ticket }) {
  return (
    <Stack gap="sm">
      {t.thread
        .filter((e) => e.role !== 'opener')
        .map((e) => (
          <Box border padding="sm" radius="md" background={e.by === 'user' ? 'muted' : 'none'}>
            <Stack gap="xs">
              <Row justify="between">
                <Text weight="semibold" size="sm">
                  {e.by === 'user' ? 'あなた' : e.by}
                </Text>
                <RelativeTime at={Date.parse(e.at)} muted />
              </Row>
              {e.choice ? <Badge tone="accent">{t.choices.find((c) => c.id === e.choice)?.label ?? e.choice}</Badge> : null}
              {e.text ? <Text size="sm">{e.text}</Text> : null}
              {(e.images ?? []).map((img) => (
                <Picture id={t.id} img={img} size="md" />
              ))}
              {deliveryText(e) ? (
                <Text size="xs" tone={e.delivery?.state === 'failed' ? 'danger' : undefined} muted={e.delivery?.state !== 'failed'}>
                  {deliveryText(e)}
                </Text>
              ) : null}
            </Stack>
          </Box>
        ))}
    </Stack>
  )
}

function Detail({ t }: { t: Ticket }) {
  const active = t.status !== 'done'
  return (
    <Stack gap="md">
      <Row gap="xs" wrap>
        <Badge tone={URGENCY[t.urgency].tone}>{URGENCY[t.urgency].label}</Badge>
        <Badge>{KIND[t.kind]}</Badge>
        <Badge tone={STATUS[t.status].tone}>{STATUS[t.status].label}</Badge>
      </Row>
      <Heading level={2}>{t.title}</Heading>
      {t.body ? <Markdown content={t.body} /> : null}
      {t.images.map((img) => (
        <Picture id={t.id} img={img} size="full" />
      ))}
      <Targets t={t} />
      {t.links.length ? (
        <Stack gap="xs">
          {t.links.map((l) => (
            <Link onPress={() => void shell.openExternal(l.url)}>{l.label}</Link>
          ))}
        </Stack>
      ) : null}
      <Text muted size="xs">
        出どころ: {[t.origin.taskId, t.origin.dispatch, t.origin.messageId].filter(Boolean).join(' · ') || '—'} / 届け先:{' '}
        {t.deliverTo.kind === 'reply' ? `reply ${t.deliverTo.id}` : t.deliverTo.to}
      </Text>
      <Thread t={t} />
      {active && t.choices.length ? (
        <Row gap="xs" wrap>
          {t.choices.map((c) => (
            <Button disabled={read(busy)} onPress={() => answer(c.id)}>
              {c.label}
            </Button>
          ))}
        </Row>
      ) : null}
      {active ? (
        <Stack gap="xs">
          <Textarea label="コメント・追加の頼みごと" value={draftFor(t.id)} rows={3} disabled={read(busy)} onChange={(v) => set(draft, { id: t.id, text: v })} />
          <Row justify="end">
            <Button variant="outline" icon="next" disabled={read(busy) || !draftFor(t.id).trim()} onPress={() => answer()}>
              送る
            </Button>
          </Row>
        </Stack>
      ) : null}
      {read(error) ? <Callout tone="danger" title="できなかった">{read(error)}</Callout> : null}
    </Stack>
  )
}

export default function Panel() {
  const list = read(tickets)
  const t = read(current)
  if (list === null) return <Text muted>読み込み中…</Text>
  const waiting = list.filter((x) => x.status === 'user').length
  return (
    <Stack gap="md">
      <Row justify="between">
        <Heading>受け箱</Heading>
        <Badge tone={waiting ? 'accent' : 'neutral'}>あなた待ち {waiting}</Badge>
      </Row>
      {list.length === 0 ? (
        <EmptyState icon="bell" title="チケットは無い" description="窓口が inbox add で積むと、ここに出る" />
      ) : (
        <List label="チケット">
          {list.map((x) => (
            <ListItem
              title={x.title}
              description={`${URGENCY[x.urgency].label} · ${KIND[x.kind]} · ${STATUS[x.status].label}`}
              icon={x.status === 'done' ? 'check' : x.status === 'user' ? 'bell' : 'agent'}
              current={t?.id === x.id}
              onPress={() => open(x.id)}
            />
          ))}
        </List>
      )}
      {t ? <Detail t={t} /> : null}
    </Stack>
  )
}
