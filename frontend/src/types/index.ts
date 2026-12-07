// Shapes returned by the FastAPI backend (see docs/API.md and /api/docs).

export type Role = 'CUSTOMER' | 'ADMIN'
export type Relationship = 'self' | 'spouse' | 'child'
export type Cover = 500000 | 1000000 | 2000000
export const COVERS: Cover[] = [500000, 1000000, 2000000]

export interface User {
  id: number
  role: Role
  email: string
  mobile: string | null
  mobileVerified: boolean
  fullName: string | null
  dob?: string
  age?: number
  panMasked?: string
  pinCode?: string
  city?: string | null
  kycStatus?: 'VERIFIED' | 'PENDING' | string
  renewalReminders?: boolean
}

export interface PlanFeatures {
  roomRent: string
  copayPct: number
  waitingPeriodMonths: number
  restoration: string
  maternity: string
  hasMaternity: boolean
  cashlessHospitals: number
  claimSettlementRatio: number
}

export interface Plan {
  id: string
  code: string
  name: string
  insurer: string
  popular: boolean
  features: PlanFeatures
  annualPremium?: number | null
  available?: boolean
  unavailableReason?: string | null
}

export interface AdminPlan extends Plan {
  status: 'ACTIVE' | 'INACTIVE'
  rates: { sumInsured: number; basePremium: number }[]
}

export interface QuoteMember {
  relationship: Relationship
  age: number
  name?: string | null
}

/** What the customer is pricing: who, how much cover, where. Kept in the browser between pages. */
export interface QuoteInput {
  selfAge: number
  spouseAge: number | null
  childAges: number[]
  cover: Cover
  pin: string
}

export interface Addon {
  code: string
  name: string
  price: number
}

export interface Breakdown {
  base: number
  familyType: string
  familyFactor: number
  eldestAge: number
  ageFactor: number
  planPremium: number
  discountPct: number
  discount: number
  addons: Addon[]
  addonsTotal: number
  taxPct: number
  taxes: number
  total: number
  monthly: number
  ratingVersion: string
}

export interface QuotePreview {
  plan: { id: string; code: string; name: string; insurer: string }
  members: QuoteMember[]
  sumInsured: number
  breakdown: Breakdown
}

export interface SavedQuote extends QuotePreview {
  id: number
  quoteRef: string
  validTill: string
}

export interface QuoteSummary {
  id: number
  quoteRef: string
  planId: string
  planName: string
  sumInsured: number
  members: QuoteMember[]
  planPremium: number
  discount: number
  addons: Record<string, number>
  addonsTotal: number
  taxes: number
  total: number
  monthly: number
  validTill: string
  expired: boolean
}

/** The quote being built on the premium-breakdown page. */
export interface DraftQuote {
  planId: string
  planName: string
  cover: Cover
  members: QuoteMember[]
  addons: string[]
}

export type UnderwritingStatus = 'ACCEPTED' | 'REFERRED' | 'DECLINED'

export interface Proposal {
  id: number
  quoteRef: string
  status: UnderwritingStatus
  reasons: string[]
  checks: string[]
  canPay: boolean
  members: { name: string; dob: string; relationship: Relationship; has_condition: boolean; condition_details: string | null; condition_since: string | null }[]
  nominee: { name: string; relationship: string; share: number }
  address: string
  pinCode: string
  total: number
}

export interface PolicyBrief {
  id: number
  policyNo: string
  startDate: string
  endDate: string
  freeLookEnd: string
  wordingVersion: string
  premiumPaid: number
}

export interface PaymentResult {
  paymentId: number
  status: 'SUCCESS' | 'FAILED'
  amount: number
  method: 'UPI' | 'CARD' | 'NETBANKING'
  failureReason: string | null
  policy: PolicyBrief | null
  message?: string
  paidAt?: string
  sandbox?: boolean
}

export interface PolicyMember {
  id: number
  name: string
  dob: string
  relationship: Relationship
}

export interface Policy {
  id: number
  policyNo: string
  planId: string
  planName: string
  insurer: string
  sumInsured: number
  startDate: string
  endDate: string
  premiumPaid: number
  status: string // "Active" | "Expired" | "Cancelled" | "Starts on 26 Nov 2026"
  freeLookEnd: string
  canCancel: boolean
  wordingVersion: string
  nominee: { name: string; relationship: string; share: number } | null
  members: PolicyMember[]
  refundAmount: number | null
  renewal: { daysUntilRenewal: number; dueSoon: boolean; inGracePeriod: boolean; graceDays: number; canRenew: boolean }
  message?: string
}

export type ClaimStatus = 'INTIMATED' | 'DOCUMENTS_COMPLETE' | 'ELIGIBILITY_CHECK' | 'DECIDED'
export type DocType = 'ID_CARD' | 'DOCTORS_ADVICE' | 'COST_ESTIMATE' | 'DISCHARGE_SUMMARY'

export interface Claim {
  id: number
  claimNo: string
  policyId: number
  policyNo: string
  planName: string
  member: string
  hospital: string
  admissionDate: string
  mode: 'CASHLESS' | 'REIMBURSEMENT'
  cause: 'ILLNESS' | 'ACCIDENT'
  estimate: number
  status: ClaimStatus
  decision: string | null
  tracker: { step: string; status: 'DONE' | 'PENDING'; date: string | null; note?: string }[]
  eligibility: { eligible: boolean; payableEstimate: string; wordingVersion: string; reasons: string[]; note: string } | null
  documents: { type: DocType; label: string; status: 'DUE' | 'RECEIVED' | string; fileName: string | null; uploadedAt: string | null; note: string | null }[]
}

export interface RatingFactor {
  factor_type: 'family' | 'age_band'
  key: string
  min_age: number | null
  max_age: number | null
  value: number
  version: string
}

export interface AuditItem {
  id: number
  actor_id: number | null
  action: string
  entity: string
  entity_id: string
  detail: Record<string, unknown> | null
  at: string
}
