// パネルとワーカーの取り決め。src/panel.tsx と src/worker.ts の両方が読む。
export {}

/**
 * パネルの中に画像を出すか。Orca 1.4.281 の components の Image は data: URL を描かないので、いまは出さない。
 * パネルとワーカーの両方がこれを読む(ワーカーは false の間、base64 を付けない)。
 */
export const INLINE_IMAGES = false

export type Kind = 'decide' | 'read' | 'type' | 'hand'
export type Urgency = 'now' | 'today' | 'later'
export type Status = 'user' | 'agent' | 'done'

export type Delivery = { state: 'pending' | 'sent' | 'failed'; at?: string; messageId?: string; error?: string }

export type Entry = {
  seq: number
  at: string
  by: string
  role?: 'opener'
  text: string
  choice?: string
  images?: { file: string; alt: string; src?: string }[]
  delivery?: Delivery
}

export type Ticket = {
  schema: 1
  id: string
  kind: Kind
  urgency: Urgency
  title: string
  body: string
  images: { file: string; alt: string; src?: string }[]
  links: { url: string; label: string }[]
  choices: { id: string; label: string }[]
  status: Status
  createdAt: string
  updatedAt: string
  origin: { run?: string; dispatch?: string; taskId?: string; messageId?: string }
  deliverTo: { kind: 'send'; to: string } | { kind: 'reply'; id: string }
  thread: Entry[]
}

export type Summary = Pick<Ticket, 'id' | 'kind' | 'urgency' | 'title' | 'status' | 'updatedAt'>

declare module 'orca' {
  interface PluginRequests {
    'inbox.list': { output: { tickets: Summary[]; dir: string } }
    /** 画像は、パネルが描けるときだけ src に data: URL を入れて返す。 */
    'inbox.get': { input: { id: string }; output: Ticket }
    /** 画像を OS の既定のビューアで開く(パネルが Image を描けない Orca のため)。 */
    'inbox.openImage': { input: { id: string; file: string }; output: { opened: boolean } }
    /** ユーザーの答え。書き足してから、届け先に送る。 */
    'inbox.answer': { input: { id: string; choice?: string; text?: string }; output: Ticket }
  }
  interface PluginPanelEvents {
    'inbox.changed': { waiting: number }
  }
}
