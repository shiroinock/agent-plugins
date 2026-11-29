// lib/store.mjs の型(ワーカーが使う分だけ)。
export function stateDir(env?: Record<string, string | undefined>): string
export function inboxDir(env?: Record<string, string | undefined>): string
export function listTickets(root?: string): unknown[]
export function readTicket(id: string, root?: string): unknown
export function appendEntry(id: string, entry: { by: string; text?: string; choice?: string; images?: string[]; status?: string }, root?: string): { ticket: unknown; entry: unknown }
export function markDelivery(id: string, seq: number, delivery: { state: string; messageId?: string; error?: string }, root?: string): any
export function closeTicket(id: string, by: string, text?: string, root?: string): unknown
export function imageDataUrl(id: string, file: string, root?: string): string
export function addTicket(input: Record<string, unknown>, root?: string): unknown
export function imagePath(id: string, file: string, root?: string): string
export function sanitizeTicket<T>(t: T): T
export const TO_RE: RegExp
export const MSG_RE: RegExp
export function parseTarget(kind: string, s: string): unknown
export function checkTarget(t: unknown): unknown
