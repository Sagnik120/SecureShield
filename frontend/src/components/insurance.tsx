import { Link, useNavigate } from 'react-router-dom'
import { BadgeIndianRupee, Building2, Check, GitCompare, Hourglass, Percent, Plus, Star, Users, X } from 'lucide-react'
import { COVERS, type Breakdown, type Cover, type Plan, type QuoteInput, type QuoteMember } from '@/types'
import { membersOf } from '@/services/api'
import { store, useApp } from '@/store/app'
import { cx, inr, lakh, num } from '@/utils/format'
import { useToast } from './ui'

export const planTagline = (p: Plan) =>
  [p.features.copayPct ? `${p.features.copayPct}% co-pay` : 'No co-pay', p.features.roomRent, p.features.hasMaternity ? 'maternity cover' : null]
    .filter(Boolean).join(' · ')

export function PlanCard({ plan, input }: { plan: Plan; input: QuoteInput }) {
  const compare = useApp((s) => s.compare)
  const toast = useToast()
  const inCompare = compare.includes(plan.id)
  const ok = plan.available !== false && plan.annualPremium != null
  return (
    <article className={cx('card flex flex-col gap-4', !ok && 'opacity-70')}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="mb-1.5 flex flex-wrap gap-1.5">
            <span className="chip">{plan.code}</span>
            {plan.popular && <span className="chip chip-lime">Popular</span>}
            {plan.features.hasMaternity && <span className="chip chip-lavender">Maternity</span>}
          </div>
          <h3 className="text-xl font-semibold tracking-tight">{plan.name}</h3>
          <p className="text-[13px] text-muted">{plan.insurer}</p>
        </div>
        <span className="inline-flex items-center gap-1 text-sm font-semibold"><Star size={15} className="fill-star text-star" /> {plan.features.claimSettlementRatio}%</span>
      </div>
      <p className="text-sm text-ink-2">{planTagline(plan)}</p>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-2.5 rounded-2xl bg-surface-2 p-3.5 text-[13px]">
        {[
          [BadgeIndianRupee, 'Restoration', plan.features.restoration],
          [Percent, 'Co-payment', plan.features.copayPct ? `${plan.features.copayPct}%` : 'None'],
          [Hourglass, 'PED waiting', `${plan.features.waitingPeriodMonths} months`],
          [Building2, 'Cashless hospitals', num(plan.features.cashlessHospitals)],
        ].map(([Icon, k, v]) => {
          const I = Icon as typeof Star
          return (
            <div key={k as string} className="grid gap-0.5">
              <dt className="flex items-center gap-1.5 text-muted"><I size={13} /> {k as string}</dt>
              <dd className="font-semibold">{v as string}</dd>
            </div>
          )
        })}
      </dl>
      <div className="mt-auto flex items-end justify-between gap-3">
        <div>
          <span className="text-[12.5px] text-muted">Annual premium · {lakh(input.cover)} cover</span>
          {ok ? <strong className="block text-[26px] font-medium leading-tight tracking-[-0.03em]">{inr(plan.annualPremium!)}</strong> : <strong className="block text-sm font-semibold text-[#c0262d]">Not available — {plan.unavailableReason}</strong>}
          <span className="text-[11.5px] text-muted">before 5% online discount & add-ons</span>
        </div>
        <button
          onClick={() => { if (!store.toggleCompare(plan.id)) toast('You can compare up to 3 plans', 'error') }}
          className={cx('btn btn-xs', inCompare ? 'btn-dark' : 'btn-light')}
          aria-pressed={inCompare}
        >
          {inCompare ? <Check size={14} /> : <GitCompare size={14} />} Compare
        </button>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Link to={`/plans/${plan.id}`} className="btn btn-light btn-sm">View details</Link>
        <QuoteButton plan={plan} input={input} disabled={!ok} />
      </div>
    </article>
  )
}

/** Starts the checkout: stores the draft quote and opens the premium breakdown (sign-in required). */
export function QuoteButton({ plan, input, disabled, className = 'btn btn-dark btn-sm', label = 'Get quote' }: { plan: Pick<Plan, 'id' | 'name'>; input: QuoteInput; disabled?: boolean; className?: string; label?: string }) {
  const navigate = useNavigate()
  return (
    <button
      disabled={disabled}
      className={className}
      onClick={() => {
        store.setDraft({ planId: plan.id, planName: plan.name, cover: input.cover, members: membersOf(input), addons: [] })
        navigate('/app/quote')
      }}
    >
      {label}
    </button>
  )
}

export function BreakdownTable({ b, compact }: { b: Breakdown; compact?: boolean }) {
  const rows: [string, string, number, string?][] = [
    ['Base premium', `Plan base rate for this cover`, b.base],
    ['Plan premium', `× ${b.familyFactor} family (${b.familyType}) × ${b.ageFactor} age band (eldest ${b.eldestAge})`, b.planPremium],
    ['Online discount', `${b.discountPct}% for buying online`, -b.discount, 'good'],
    ...b.addons.map((a) => [`Add-on: ${a.name}`, 'Optional cover', a.price] as [string, string, number]),
    ['Taxes', `${b.taxPct}% on the taxable premium`, b.taxes],
  ]
  return (
    <div className="grid gap-0.5">
      {rows.map(([k, d, v, tone]) => (
        <div key={k} className="flex items-center justify-between gap-3 border-b border-surface-3 py-2.5 text-sm">
          <div className="min-w-0">
            <div className="font-semibold">{k}</div>
            {!compact && <div className="text-[12.5px] text-muted">{d}</div>}
          </div>
          <span className={cx('font-semibold tabular-nums', tone === 'good' && 'text-[#3f7a12]')}>{v < 0 ? `− ${inr(-v)}` : inr(v)}</span>
        </div>
      ))}
      <div className="mt-2 flex items-center justify-between rounded-2xl bg-ink px-4 py-3.5 text-white">
        <span className="font-semibold">Total payable<span className="block text-[12px] font-medium text-[#b9b9c2]">≈ {inr(b.monthly)}/month · rating {b.ratingVersion}</span></span>
        <strong className="text-2xl font-medium tracking-tight tabular-nums">{inr(b.total)}</strong>
      </div>
    </div>
  )
}

const ageInput = (v: number, on: (n: number) => void, min = 0) => (
  <input className="input" type="number" min={min} max={99} value={v} onChange={(e) => on(Math.max(0, Math.min(120, +e.target.value || 0)))} />
)

/** Who is covered (self, spouse, up to two children) + cover + PIN. Ages must match the proposal later. */
export function QuoteInputs({ value, onChange, dense }: { value: QuoteInput; onChange: (v: QuoteInput) => void; dense?: boolean }) {
  const set = (patch: Partial<QuoteInput>) => onChange({ ...value, ...patch })
  return (
    <div className="grid gap-3">
      <div className={cx('grid gap-3', dense ? 'sm:grid-cols-2 lg:grid-cols-4' : 'sm:grid-cols-2')}>
        <label className="field"><span className="label">Your age</span>{ageInput(value.selfAge, (n) => set({ selfAge: n }), 18)}</label>
        <label className="field">
          <span className="label flex items-center justify-between">Spouse age
            <button type="button" className="text-[12px] font-semibold text-muted hover:text-ink" onClick={() => set({ spouseAge: value.spouseAge == null ? Math.max(18, value.selfAge - 2) : null })}>{value.spouseAge == null ? '+ Add' : 'Remove'}</button>
          </span>
          {value.spouseAge == null ? <input className="input" disabled value="Not covered" /> : ageInput(value.spouseAge, (n) => set({ spouseAge: n }), 18)}
        </label>
        <label className="field">
          <span className="label">Sum insured</span>
          <select className="input" value={value.cover} onChange={(e) => set({ cover: +e.target.value as Cover })}>
            {COVERS.map((s) => <option key={s} value={s}>{lakh(s)}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="label">PIN code</span>
          <input className="input" inputMode="numeric" maxLength={6} value={value.pin} onChange={(e) => set({ pin: e.target.value.replace(/\D/g, '') })} />
        </label>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        {value.childAges.map((a, i) => (
          <label key={i} className="field w-[130px]">
            <span className="label flex items-center justify-between">Child {i + 1}
              <button type="button" aria-label={`Remove child ${i + 1}`} className="text-muted hover:text-ink" onClick={() => set({ childAges: value.childAges.filter((_, j) => j !== i) })}><X size={14} /></button>
            </span>
            {ageInput(a, (n) => set({ childAges: value.childAges.map((x, j) => (j === i ? n : x)) }))}
          </label>
        ))}
        {value.childAges.length < 2 && (
          <button type="button" className="btn btn-light btn-xs mb-1.5" onClick={() => set({ childAges: [...value.childAges, 5] })}><Plus size={14} /> Add child</button>
        )}
      </div>
    </div>
  )
}

export const describeMembers = (members: QuoteMember[]) =>
  members.map((m) => `${m.relationship === 'self' ? 'You' : m.relationship === 'spouse' ? 'Spouse' : 'Child'} ${m.age}`).join(', ')

export function MembersSummary({ input, members, cover }: { input?: QuoteInput; members?: QuoteMember[]; cover?: number }) {
  const ms = members ?? (input ? membersOf(input) : [])
  const c = cover ?? input?.cover
  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-muted">
      <Users size={15} /> {describeMembers(ms)}{c ? ` · ${lakh(c)}` : ''}
    </span>
  )
}
