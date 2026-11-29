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
  type PanelContext
} from 'orca'
import type { Entry, Kind, Status, Summary, Ticket, Urgency } from './protocol'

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

/**
 * 画像。Orca 1.4.281 では ui.has('Image') が true でも data: URL の Image が「この版では使えない」と出るので、
 * spike ではワーカーに OS のビューアで開いてもらうボタンにする。Image が描ける版では INLINE_IMAGES を true にする。
 */
const INLINE_IMAGES = false
function Picture({ id, img, size }: { id: string; img: { file: string; alt: string; src?: string }; size: 'md' | 'full' }) {
  if (INLINE_IMAGES && img.src && ui.has('Image')) return <Image src={img.src} alt={img.alt} size={size} rounded />
  return (
    <Button variant="outline" size="sm" icon="file" onPress={() => void plugin.request('inbox.openImage', { id, file: img.file })}>
      画像を開く: {img.alt}
    </Button>
  )
}

async function loadList(): Promise<void> {
  const r = await plugin.request('inbox.list')
  set(tickets, r.tickets)
}

async function open(id: string): Promise<void> {
  set(selected, id)
  set(error, null)
  const t = id ? await plugin.request('inbox.get', { id }) : null
  showIfSelected(t, id)
}

/** 返ってきたチケットは、いま選んでいるものと同じときだけ出す(前後して返っても、出すものと選んだものがずれない)。 */
function showIfSelected(t: Ticket | null, id: string): void {
  if (read(selected) === id) set(current, t)
}

function draftFor(id: string): string {
  const d = read(draft)
  return d.id === id ? d.text : ''
}

async function answer(choice?: string): Promise<void> {
  const t = read(current)
  if (!t) return
  const text = draftFor(t.id).trim()
  if (!choice && !text) return
  set(busy, true)
  set(error, null)
  try {
    const after = await plugin.request('inbox.answer', { id: t.id, choice, text: text || undefined }, { timeoutMs: 60000 })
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
      {read(error) ? <Callout tone="danger" title="送れなかった">{read(error)}</Callout> : null}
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
