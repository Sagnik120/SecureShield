import type { Cover, Plan, QuoteInput } from '@/types'
import { listPlans } from './api'

/**
 * Plan Advisor (rules-based). Reads requirements from plain text, then ranks the plans the
 * backend returns. Premiums always come from GET /api/plans (the server rating engine) —
 * nothing is priced in the browser. The LLM advisor (AI-A) will replace extract/rank in the backend.
 */

export interface Requirements {
  age?: number
  spouse?: boolean
  spouseAge?: number
  children?: number
  childAges?: number[]
  budget?: number
  cover?: Cover
  maternity?: boolean
  noCopay?: boolean
  anyRoom?: boolean
  shortWait?: boolean
  pin?: string
}

export interface Recommendation {
  plan: Plan
  rank: number
  premium: number
  withinBudget: boolean | null
  reasons: string[]
  score: number
}

export interface AdvisorReply {
  kind: 'clarify' | 'recommend' | 'no_match'
  text: string
  requirements: Requirements
  recommendations: Recommendation[]
  input?: QuoteInput
}

const WORDS: Record<string, number> = { one: 1, two: 2, a: 1, an: 1 }
const parseAmount = (raw: string, unit?: string) => {
  const n = parseFloat(raw.replace(/,/g, ''))
  const u = (unit ?? '').toLowerCase()
  if (u.startsWith('k') || u.startsWith('th')) return n * 1000
  if (u.startsWith('l')) return n * 100000
  if (u.startsWith('c')) return n * 10000000
  return n
}
const snapCover = (n: number): Cover => (n <= 750000 ? 500000 : n <= 1500000 ? 1000000 : 2000000)

export function extractRequirements(text: string, prev: Requirements): Requirements {
  const t = text.toLowerCase()
  const r: Requirements = { ...prev }

  const age = t.match(/(?:i am|i'm|im|age|aged|my age is)\s*(\d{2})\b/) || t.match(/\b(\d{2})\s*(?:years?|yrs?|y\/o|yo)\b/)
  if (age) r.age = +age[1]
  else if (/^\s*\d{2}\s*$/.test(t)) r.age = +t.trim()

  if (/\b(wife|husband|spouse|partner|married|couple)\b/.test(t)) r.spouse = true
  const sAge = t.match(/(?:wife|husband|spouse|partner)\s*(?:is|aged|of)?\s*(\d{2})/)
  if (sAge) r.spouseAge = +sAge[1]
  if (/\b(just me|only me|myself|single|individual|alone)\b/.test(t)) { r.spouse = false; r.children = r.children ?? 0 }

  const kids = t.match(/(\d|one|two|a|an)\s*(?:kids?|children|child|sons?|daughters?)/)
  if (kids) r.children = Math.min(2, WORDS[kids[1]] ?? +kids[1])
  if (/\bno (kids|children)\b/.test(t)) r.children = 0
  const kidAges = [...t.matchAll(/(?:kids?|child|son|daughter)[^\d]{0,12}(\d{1,2})\b/g)].map((m) => +m[1]).filter((a) => a <= 25)
  if (kidAges.length) r.childAges = kidAges.slice(0, 2)

  const budget = t.match(/(?:budget|under|below|within|upto|up to|max|spend)\s*(?:of|is|around)?\s*(?:rs\.?|₹|inr)?\s*(\d[\d,.]*)\s*(k|thousand|l|lakh|lac)?/)
  if (budget) r.budget = parseAmount(budget[1], budget[2])
  const cover = t.match(/(?:cover|coverage|sum insured|si)\s*(?:of|is|around)?\s*(?:rs\.?|₹)?\s*(\d[\d,.]*)\s*(l|lakh|lac|cr|crore|k)?/) || t.match(/([\d.]+)\s*(l|lakh|lac|cr|crore)\b/)
  if (cover) r.cover = snapCover(parseAmount(cover[1], cover[2] ?? 'l'))

  if (/matern|pregnan|deliver|baby plan/.test(t)) r.maternity = true
  if (/no co-?pay|zero co-?pay|without co-?pay/.test(t)) r.noCopay = true
  if (/any room|private room|room rent|no cap/.test(t)) r.anyRoom = true
  if (/short wait|less wait|pre-?existing|ped/.test(t)) r.shortWait = true
  const pin = t.match(/\b([1-9]\d{5})\b/)
  if (pin) r.pin = pin[1]
  return r
}

export const toQuoteInput = (r: Requirements): QuoteInput => {
  const self = r.age ?? 30
  const n = Math.min(2, r.children ?? 0)
  return {
    selfAge: self,
    spouseAge: r.spouse ? r.spouseAge ?? Math.max(18, self - 2) : null,
    childAges: Array.from({ length: n }, (_, i) => r.childAges?.[i] ?? 5),
    cover: r.cover ?? 1000000,
    pin: r.pin ?? '411013',
  }
}

function rank(plans: Plan[], r: Requirements): Recommendation[] {
  const out: Recommendation[] = []
  for (const plan of plans) {
    if (plan.annualPremium == null) continue
    const f = plan.features
    const premium = plan.annualPremium
    const reasons: string[] = []
    let score = 50
    const withinBudget = r.budget ? premium <= r.budget : null
    if (withinBudget === true) { score += 25; reasons.push(`Fits your ₹${r.budget!.toLocaleString('en-IN')} budget`) }
    if (withinBudget === false) score -= Math.min(40, ((premium - r.budget!) / r.budget!) * 60)
    if (r.spouse || r.children) { if (plan.popular) { score += 8; reasons.push('Popular with families') } }
    if (r.maternity) {
      if (f.hasMaternity) { score += 20; reasons.push(`Maternity: ${f.maternity}`) } else score -= 15
    }
    if (r.noCopay || (r.age ?? 30) > 50) {
      if (f.copayPct === 0) { score += 10; reasons.push('No co-payment on claims') } else score -= 8
    }
    if (r.anyRoom && /any room/i.test(f.roomRent)) { score += 10; reasons.push('No room-rent capping') }
    if (r.shortWait) { score += Math.max(0, 36 - f.waitingPeriodMonths) / 2; reasons.push(`${f.waitingPeriodMonths}-month pre-existing disease wait`) }
    if (f.restoration !== 'None') reasons.push(`Restoration: ${f.restoration.toLowerCase()}`)
    score += (f.claimSettlementRatio - 94) * 2
    reasons.push(`${f.cashlessHospitals.toLocaleString('en-IN')} cashless hospitals, ${f.claimSettlementRatio}% claims settled`)
    out.push({ plan, rank: 0, premium, withinBudget, reasons: reasons.slice(0, 4), score })
  }
  return out.sort((a, b) => b.score - a.score).map((x, i) => ({ ...x, rank: i + 1 }))
}

export async function askAdvisor(message: string, prev: Requirements): Promise<AdvisorReply> {
  const requirements = extractRequirements(message, prev)
  const missing: string[] = []
  if (requirements.age == null) missing.push('age')
  if (requirements.spouse == null && requirements.children == null) missing.push('who to cover')
  if (missing.length) {
    const q = missing.length === 2
      ? 'To recommend the right plan, tell me your age and who should be covered (just you, spouse, kids?).'
      : missing[0] === 'age' ? 'How old are you?' : 'Who should the policy cover — just you, or your spouse and children too?'
    return { kind: 'clarify', text: q + (requirements.budget == null ? ' A rough annual budget also helps.' : ''), requirements, recommendations: [] }
  }
  if ((requirements.age ?? 0) > 65 || (requirements.age ?? 0) < 18) {
    return { kind: 'no_match', text: `Our plans accept adults aged 18 to 65 at entry, so I can't recommend a plan for age ${requirements.age}. A licensed advisor can help with senior-citizen cover.`, requirements, recommendations: [] }
  }
  const input = toQuoteInput(requirements)
  const { plans } = await listPlans(input)
  const recs = rank(plans, requirements)
  if (!recs.length) {
    return { kind: 'no_match', text: 'None of our plans can be priced for that family and cover. Try a different cover amount.', requirements, recommendations: [], input }
  }
  const within = recs.filter((x) => x.withinBudget !== false).length
  const text = requirements.budget
    ? within
      ? `Here are ${Math.min(3, recs.length)} plans ranked for you — ${within} fit within your budget.`
      : `No plan fits within ₹${requirements.budget.toLocaleString('en-IN')}. These are the closest options, ranked by value.`
    : 'Here are plans ranked for your needs. Share a budget and I’ll flag which ones fit.'
  return { kind: 'recommend', text, requirements, recommendations: recs.slice(0, 3), input }
}
