import { useSyncExternalStore } from 'react'
import { getToken, onUnauthorized, setToken } from '@/api'
import { me } from '@/services/api'
import type { DraftQuote, QuoteInput, User } from '@/types'

/**
 * Small browser-side store. It holds only the signed-in user (from /api/me) and what the
 * customer is pricing (quick-quote details, compare list, draft quote). All records live on the server.
 */
export interface AppState {
  user: User | null
  /** true until the stored token has been checked with /api/me */
  restoring: boolean
  quoteInput: QuoteInput
  compare: string[]
  draft: DraftQuote | null
}

// The Kulkarni family from the problem statement: self 35, spouse 33, one child of 6, ₹10 lakh, Pune.
export const DEFAULT_QUOTE: QuoteInput = { selfAge: 35, spouseAge: 33, childAges: [6], cover: 1000000, pin: '411013' }

const KEY = 'ss.web.v1'
const load = (): Pick<AppState, 'quoteInput' | 'compare' | 'draft'> => {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw) {
      const s = JSON.parse(raw)
      return { quoteInput: { ...DEFAULT_QUOTE, ...s.quoteInput }, compare: s.compare ?? [], draft: s.draft ?? null }
    }
  } catch {
    /* ignore */
  }
  return { quoteInput: DEFAULT_QUOTE, compare: [], draft: null }
}

let state: AppState = { user: null, restoring: !!getToken(), ...load() }
const listeners = new Set<() => void>()

function set(patch: Partial<AppState>) {
  state = { ...state, ...patch }
  try {
    localStorage.setItem(KEY, JSON.stringify({ quoteInput: state.quoteInput, compare: state.compare, draft: state.draft }))
  } catch {
    /* storage unavailable: keep in memory */
  }
  listeners.forEach((l) => l())
}

export const store = {
  get: () => state,
  subscribe(l: () => void) {
    listeners.add(l)
    return () => listeners.delete(l)
  },
  signIn(token: string, user: User) {
    setToken(token)
    set({ user, restoring: false })
  },
  signOut() {
    setToken(null)
    set({ user: null, restoring: false, draft: null })
  },
  setUser(user: User) {
    set({ user })
  },
  setQuoteInput(quoteInput: QuoteInput) {
    set({ quoteInput })
  },
  toggleCompare(id: string) {
    const has = state.compare.includes(id)
    if (!has && state.compare.length >= 3) return false
    set({ compare: has ? state.compare.filter((x) => x !== id) : [...state.compare, id] })
    return true
  },
  setCompare(ids: string[]) {
    set({ compare: ids.slice(0, 3) })
  },
  setDraft(draft: DraftQuote | null) {
    set({ draft })
  },
}

export function useApp<T>(selector: (s: AppState) => T): T {
  return useSyncExternalStore(store.subscribe, () => selector(state))
}

// Restore the session from a stored token once on load.
if (getToken()) {
  me()
    .then((u) => set({ user: u, restoring: false }))
    .catch((e) => (e?.status === 401 ? store.signOut() : set({ restoring: false })))
}
onUnauthorized(() => set({ user: null, restoring: false }))
