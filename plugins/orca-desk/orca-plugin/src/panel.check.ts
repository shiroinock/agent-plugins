// `orca plugin check` がシナリオごとにパネルを描く。ワーカーの代わりに requests で答える。
import { defineCheck } from 'orca/testing'
import { ticket, withTargets } from './fixtures'

export default defineCheck({
  empty: { requests: { 'inbox.list': { tickets: [], dir: '/x' } } },
  one: {
    requests: {
      'inbox.list': { tickets: [ticket], dir: '/x' },
      'inbox.get': ticket
    },
    persisted: { plugin: { selected: ticket.id } }
  },
  targets: {
    requests: {
      'inbox.list': { tickets: [withTargets], dir: '/x' },
      'inbox.get': withTargets
    },
    persisted: { plugin: { selected: withTargets.id } }
  }
})
