import { api, type ApiFailure } from '@/api'
import type {
  AdminPlan, Addon, AuditItem, Claim, Cover, DocType, PaymentResult, Plan, Policy, Proposal, QuoteInput, QuoteMember, QuotePreview,
  QuoteSummary, RatingFactor, SavedQuote, User,
} from '@/types'

/**
 * Typed wrappers over the backend. Every call goes through src/api.js.
 * Premiums, underwriting and claim eligibility are always calculated on the server.
 */

export const errorText = (e: unknown, fallback = 'Something went wrong. Please try again.') =>
  (e && typeof e === 'object' && 'error' in e && typeof (e as ApiFailure).error === 'string' ? (e as ApiFailure).error : fallback)

export const fieldErrors = (e: unknown): Record<string, string> =>
  ((e && typeof e === 'object' && 'fields' in e && (e as ApiFailure).fields) || {}) as Record<string, string>

/** Validation errors joined into one readable line ("Validation failed" alone is not useful). */
export const fullError = (e: unknown, fallback?: string) => {
  const f = Object.values(fieldErrors(e))
  return f.length ? f.join('. ') : errorText(e, fallback)
}

// ---------- members helpers ----------
export const membersOf = (q: QuoteInput): QuoteMember[] => [
  { relationship: 'self', age: q.selfAge },
  ...(q.spouseAge != null ? [{ relationship: 'spouse' as const, age: q.spouseAge }] : []),
  ...q.childAges.map((age) => ({ relationship: 'child' as const, age })),
]
export const membersParam = (members: QuoteMember[]) => members.map((m) => `${m.relationship}:${m.age}`).join(',')

// ---------- Auth ----------
export const sendOtp = (mobile: string) => api<{ sent: boolean; sandbox: boolean; demoCode: string }>('/api/auth/otp/send', { method: 'POST', body: { mobile } })
export const verifyOtp = (mobile: string, code: string) => api<{ verified: boolean }>('/api/auth/otp/verify', { method: 'POST', body: { mobile, code } })
export interface RegisterBody {
  full_name: string; dob: string; mobile: string; email: string; pan: string; pin_code: string; password: string; confirm_password: string
  consent_terms: boolean; consent_kyc: boolean; renewal_reminders: boolean
}
export const register = (body: RegisterBody) => api<{ token: string; user: User }>('/api/auth/register', { method: 'POST', body })
export const login = (loginId: string, password: string) =>
  api<{ token: string; expiresInMinutes: number; user: User }>('/api/auth/login', { method: 'POST', body: { login: loginId, password } })
export const me = () => api<User>('/api/me')

// ---------- Plans ----------
export type PlanSort = 'premium' | 'waiting' | 'claims' | 'hospitals'
export interface PlanFilters { sort?: PlanSort; noCopay?: boolean; maternity?: boolean; maxWaitingMonths?: number | null }
export function listPlans(q: QuoteInput, f: PlanFilters = {}) {
  const p = new URLSearchParams({ members: membersParam(membersOf(q)), cover: String(q.cover), sort: f.sort ?? 'premium' })
  if (q.pin) p.set('pin', q.pin)
  if (f.noCopay) p.set('no_copay', 'true')
  if (f.maternity) p.set('maternity', 'true')
  if (f.maxWaitingMonths != null) p.set('max_waiting_months', String(f.maxWaitingMonths))
  return api<{ members: QuoteMember[]; cover: number; pin: string | null; city: string | null; note: string; plans: Plan[] }>(`/api/plans?${p}`)
}
export function comparePlans(ids: string[], members?: QuoteMember[], cover?: Cover) {
  const p = new URLSearchParams({ ids: ids.join(',') })
  if (members && cover) {
    p.set('members', membersParam(members))
    p.set('cover', String(cover))
  }
  return api<{ plans: Plan[] }>(`/api/plans/compare?${p}`)
}

// ---------- Quotes ----------
export const listAddons = () => api<{ addons: Addon[] }>('/api/quotes/addons')
const quoteBody = (planId: string, cover: Cover, members: QuoteMember[], addons: string[]) =>
  ({ plan_id: planId, sum_insured: cover, members, addons })
export const previewQuote = (planId: string, cover: Cover, members: QuoteMember[], addons: string[] = []) =>
  api<QuotePreview>('/api/quotes/preview', { method: 'POST', body: quoteBody(planId, cover, members, addons) })
export const saveQuote = (planId: string, cover: Cover, members: QuoteMember[], addons: string[] = []) =>
  api<SavedQuote>('/api/quotes', { method: 'POST', body: quoteBody(planId, cover, members, addons) })
export const myQuotes = () => api<{ quotes: QuoteSummary[] }>('/api/quotes')
export const getQuote = (ref: string) => api<QuoteSummary>(`/api/quotes/${encodeURIComponent(ref)}`)

// ---------- Proposals ----------
export interface ProposalBody {
  quote_ref: string
  members: { name: string; dob: string; relationship: string; has_condition: boolean; condition_details: string | null; condition_since: string | null }[]
  nominee: { name: string; relationship: string; share: number }
  address: string
  pin_code: string
  declaration_true: boolean
  wording_read: boolean
}
export const createProposal = (body: ProposalBody) => api<Proposal>('/api/proposals', { method: 'POST', body })
export const getProposal = (id: string | number) => api<Proposal>(`/api/proposals/${id}`)

// ---------- Payments ----------
export interface PayBody { proposal_id: number; method: 'UPI' | 'CARD' | 'NETBANKING'; upi_id?: string; card_number?: string; bank?: string }
export const pay = (body: PayBody, idempotencyKey: string) =>
  api<PaymentResult>('/api/payments', { method: 'POST', body, headers: { 'Idempotency-Key': idempotencyKey } })
export const receipt = (id: string | number) => api<PaymentResult>(`/api/payments/${id}/receipt`)

// ---------- Policies ----------
export const myPolicies = () => api<{ policies: Policy[] }>('/api/policies')
export const getPolicy = (id: string | number) => api<Policy>(`/api/policies/${id}`)
export const cancelPolicy = (id: number) => api<Policy>(`/api/policies/${id}/cancel`, { method: 'POST' })

// ---------- Claims ----------
export interface ClaimBody {
  policy_id: number; member_id: number; hospital: string; admission_date: string; mode: 'CASHLESS' | 'REIMBURSEMENT'
  cause: 'ILLNESS' | 'ACCIDENT'; estimate: number; consumables: number; related_to_declared_condition: boolean
}
export const raiseClaim = (body: ClaimBody) => api<Claim>('/api/claims', { method: 'POST', body })
export const myClaims = () => api<{ claims: Claim[] }>('/api/claims')
export const getClaim = (id: string | number) => api<Claim>(`/api/claims/${id}`)
export function uploadClaimDoc(id: number, docType: DocType, file: File) {
  const form = new FormData()
  form.append('doc_type', docType)
  form.append('file', file)
  return api<Claim>(`/api/claims/${id}/documents`, { method: 'POST', form })
}

// ---------- AI (served by the backend; the next phase adds these endpoints) ----------
export interface AskAnswer {
  answer: string
  fallback?: boolean
  notFound?: boolean
  confidence?: string | number | null
  sources?: { title?: string; section?: string; version?: string; effectiveDate?: string; excerpt?: string }[]
}
export const askKnowledge = (question: string, planId: string | null) =>
  api<AskAnswer>('/api/ai/knowledge/ask', { method: 'POST', body: { question, plan_id: planId } })

// ---------- Admin ----------
export const adminPlans = () => api<{ plans: AdminPlan[] }>('/api/admin/plans')
export const adminUpdatePlan = (id: string, changes: Record<string, unknown>) => api<AdminPlan>(`/api/admin/plans/${id}`, { method: 'PATCH', body: changes })
export const adminCreatePlan = (body: Record<string, unknown>) => api<AdminPlan>('/api/admin/plans', { method: 'POST', body })
export const adminSetRate = (id: string, sumInsured: number, basePremium: number) =>
  api<AdminPlan>(`/api/admin/plans/${id}/rates`, { method: 'PUT', body: { sum_insured: sumInsured, base_premium: basePremium } })
export const adminFactors = () => api<{ factors: RatingFactor[] }>('/api/admin/rating-factors')
export const adminSetFactor = (type: string, key: string, value: number) =>
  api<{ factorType: string; key: string; value: number; version: string }>(`/api/admin/rating-factors/${type}/${encodeURIComponent(key)}`, { method: 'PUT', body: { value } })
export const adminAudit = (limit = 50, offset = 0) => api<{ items: AuditItem[] }>(`/api/admin/audit-log?limit=${limit}&offset=${offset}`)

// ---------- Platform ----------
export const health = () => api<{ status: string }>('/api/health')
