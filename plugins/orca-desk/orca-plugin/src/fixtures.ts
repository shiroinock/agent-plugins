// 試しと plugin check が使うチケット。Orca のパネルとワーカーは読まない。
import type { Ticket } from './protocol'

export const ticket: Ticket = {
  schema: 1,
  id: 't-20261129-abc123',
  kind: 'decide',
  urgency: 'now',
  title: 'PR を出してよいか',
  body: '束ね役から。**draft** で出すか、ふつうに出すか。',
  images: [],
  links: [{ url: 'https://github.com/', label: 'PR を開く' }],
  choices: [
    { id: 'draft', label: 'draft で出す' },
    { id: 'ready', label: 'ふつうに出す' }
  ],
  status: 'user',
  createdAt: '2026-11-29T10:00:00.000Z',
  updatedAt: '2026-11-29T10:00:00.000Z',
  origin: { taskId: 'task_x', dispatch: 'ctx_x', messageId: 'msg_x' },
  deliverTo: { kind: 'send', to: 'dispatch:ctx_x' },
  thread: [{ seq: 1, at: '2026-11-29T10:00:00.000Z', by: '窓口', role: 'opener', text: 'PR を出してよいか' }]
}

export const withTargets: Ticket = {
  ...ticket,
  id: 't-20261129-def456',
  kind: 'read',
  title: '画面の直しを見てほしい',
  choices: [],
  targets: [
    { kind: 'file', path: '/w/repo/src/app.tsx', startLine: 10, endLine: 20 },
    { kind: 'image', path: '/w/repo/shots/after.png' },
    { kind: 'workspace', path: '/w/repo' },
    { kind: 'pr', repo: 'o/r', number: 12, url: 'https://github.com/o/r/pull/12' }
  ]
}
