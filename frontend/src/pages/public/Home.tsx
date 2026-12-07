import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight, BadgeCheck, Bot, Building2, Clock4, FileCheck2, HeartPulse, MessageSquareText, ShieldCheck, Sparkles, Star, Zap } from 'lucide-react'
import { listPlans } from '@/services/api'
import { store, useApp } from '@/store/app'
import { useAsync } from '@/hooks/useAsync'
import { PlanCard, QuoteInputs } from '@/components/insurance'
import { Alert, Skeleton } from '@/components/ui'
import { inr } from '@/utils/format'
import type { QuoteInput } from '@/types'

const validQuote = (q: QuoteInput) => {
  if (q.selfAge < 18 || q.selfAge > 65) return 'Your age must be between 18 and 65.'
  if (q.spouseAge != null && (q.spouseAge < 18 || q.spouseAge > 65)) return 'Spouse age must be between 18 and 65.'
  if (q.childAges.some((a) => a > 25)) return 'Children can be covered up to age 25.'
  if (!/^[1-9]\d{5}$/.test(q.pin)) return 'Enter a valid 6-digit PIN code.'
  return ''
}

export default function Home() {
  const saved = useApp((s) => s.quoteInput)
  const [input, setInput] = useState<QuoteInput>(saved)
  const [err, setErr] = useState('')
  const navigate = useNavigate()
  const ready = !validQuote(input)
  const key = JSON.stringify(input)
  const { data, loading, error } = useAsync(() => (ready ? listPlans(input) : Promise.resolve(null)), [key])
  const plans = data?.plans ?? []
  const cheapest = plans.filter((p) => p.annualPremium != null).map((p) => p.annualPremium!).sort((a, b) => a - b)[0]

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const v = validQuote(input)
    if (v) return setErr(v)
    setErr('')
    store.setQuoteInput(input)
    navigate('/plans')
  }

  return (
    <div className="mx-auto max-w-[1600px] px-[clamp(16px,3vw,56px)]">
      {/* Hero */}
      <section className="grid gap-4 pt-2 lg:grid-cols-[1.2fr_1fr]">
        <div className="flex animate-rise flex-col items-start gap-6 rounded-xl3 bg-surface p-[clamp(26px,3.2vw,60px)] shadow-sm">
          <span className="chip chip-lavender"><Sparkles size={13} /> AI-assisted health insurance</span>
          <h1 className="max-w-[16ch] text-[clamp(36px,4.4vw,72px)] font-medium leading-[1.02] tracking-[-0.045em]">
            Health cover that fits your family, <span className="rounded-2xl bg-lime px-2">explained.</span>
          </h1>
          <p className="max-w-[52ch] text-[clamp(15px,1.1vw,17px)] text-ink-2">
            Compare plans side by side, see exactly how your premium is calculated, and ask questions about your policy wording.
          </p>
          <div className="flex flex-wrap gap-2.5">
            <Link to="/plans" className="btn btn-dark">Explore plans <ArrowRight size={17} /></Link>
            <Link to="/advisor" className="btn btn-light"><Bot size={17} /> Ask the AI Advisor</Link>
          </div>
          <div className="mt-auto flex flex-wrap gap-x-8 gap-y-3 pt-4">
            {[
              ['11,500', 'cashless hospitals'],
              ['97%', 'best claim settlement'],
              ['3 covers', '₹5L · ₹10L · ₹20L'],
            ].map(([v, l]) => (
              <div key={l}><strong className="block text-[28px] font-medium leading-none tracking-tight">{v}</strong><span className="text-[13px] text-muted">{l}</span></div>
            ))}
          </div>
        </div>

        {/* Quick quote */}
        <form onSubmit={submit} className="flex animate-rise flex-col gap-4 rounded-xl3 bg-dark p-[clamp(22px,2.6vw,40px)] text-white shadow-sm [animation-delay:80ms]">
          <div className="flex items-center justify-between">
            <h2 className="text-2xl font-semibold tracking-tight">Quick quote</h2>
            <span className="chip chip-lime"><Zap size={13} /> 30 seconds</span>
          </div>
          <p className="text-sm text-[#b9b9c2]">No sign-up needed. Prices come live from our rating engine.</p>
          <div className="rounded-2xl bg-surface p-4 text-ink">
            <QuoteInputs value={input} onChange={setInput} />
          </div>
          {(err || validQuote(input)) && <p className="err !text-[#ff8a8e]">{err || validQuote(input)}</p>}
          <div className="flex items-end justify-between gap-4 rounded-2xl bg-dark-2 px-4 py-3.5">
            <div>
              <span className="text-[12.5px] text-[#b9b9c2]">Plans starting from</span>
              <strong className="block text-[30px] font-medium leading-tight tracking-tight text-lime">{loading ? '…' : cheapest ? inr(cheapest) : '—'}</strong>
              <span className="text-[11.5px] text-[#8b8b94]">per year, before online discount</span>
            </div>
            <button className="btn btn-lime">See plans <ArrowRight size={17} /></button>
          </div>
        </form>
      </section>

      {/* Benefits */}
      <section className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          [BadgeCheck, 'Transparent pricing', 'Every rupee broken down — family factor, age band, discount, add-ons and tax.'],
          [Clock4, 'Instant underwriting', 'Know in seconds whether your proposal is accepted, referred or declined.'],
          [Building2, 'Cashless network', 'Up to 11,500 network hospitals across India for cashless treatment.'],
          [FileCheck2, 'Track every claim', 'From intimation to decision, with a live document checklist.'],
        ].map(([Icon, t, d], i) => {
          const I = Icon as typeof Star
          return (
            <div key={t as string} className="card" style={{ animationDelay: `${i * 50}ms` }}>
              <span className="card-icon mb-4"><I size={18} /></span>
              <h3 className="text-[17px] font-semibold">{t as string}</h3>
              <p className="mt-1 text-sm text-muted">{d as string}</p>
            </div>
          )
        })}
      </section>

      {/* Plans */}
      <section className="mt-12">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-[clamp(26px,2.4vw,38px)] font-medium tracking-[-0.04em]">Our plans</h2>
            <p className="text-muted">Prices shown for your quick-quote details above.</p>
          </div>
          <Link to="/compare" className="link">Compare side by side <ArrowRight size={16} /></Link>
        </div>
        {error && <Alert tone="error" className="mb-4">{error}</Alert>}
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {loading && !plans.length
            ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[420px]" />)
            : plans.map((p) => <PlanCard key={p.id} plan={p} input={input} />)}
        </div>
      </section>

      {/* AI section */}
      <section className="mt-12 grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-4 rounded-xl3 bg-lime p-[clamp(24px,3vw,48px)]">
          <span className="grid h-12 w-12 place-items-center rounded-full bg-ink text-lime"><Sparkles size={22} /></span>
          <h2 className="text-[clamp(24px,2.2vw,34px)] font-medium tracking-[-0.035em]">AI Plan Advisor</h2>
          <p className="max-w-md text-[#3f4a10]">Describe your family, age and budget in plain words. Get ranked plans with reasons, and see which ones fit your budget.</p>
          <div className="rounded-2xl bg-white/60 p-3.5 text-sm">“We are a couple, I'm 32, one kid of 4, budget 25k, want maternity”</div>
          <Link to="/advisor" className="btn btn-dark mt-auto self-start">Try the advisor <ArrowRight size={17} /></Link>
        </div>
        <div className="flex flex-col gap-4 rounded-xl3 bg-surface p-[clamp(24px,3vw,48px)] shadow-sm">
          <span className="grid h-12 w-12 place-items-center rounded-full bg-lavender-soft text-lavender-ink"><MessageSquareText size={22} /></span>
          <h2 className="text-[clamp(24px,2.2vw,34px)] font-medium tracking-[-0.035em]">Ask SecureShield</h2>
          <p className="max-w-md text-ink-2">Questions about waiting periods, room rent or maternity? Answers cite the policy document, section and wording version.</p>
          <div className="grid gap-2 rounded-2xl bg-surface-2 p-3.5 text-sm">
            <span className="font-semibold">Is maternity covered in Premier Health?</span>
            <span className="text-muted">After 2 years, up to ₹50,000…</span>
            <span className="chip w-fit"><ShieldCheck size={12} /> Policy wording · cited source</span>
          </div>
          <Link to="/ask" className="btn btn-light mt-auto self-start">Ask a question <ArrowRight size={17} /></Link>
        </div>
      </section>

      {/* Trust strip */}
      <section className="mt-12 grid gap-4 rounded-xl3 bg-dark p-[clamp(24px,3vw,48px)] text-white md:grid-cols-[1.3fr_1fr]">
        <div>
          <h2 className="text-[clamp(24px,2.2vw,34px)] font-medium tracking-[-0.035em]">From quote to claim, in one place.</h2>
          <p className="mt-2 max-w-lg text-[#b9b9c2]">Quick quote → compare → premium breakdown → proposal → underwriting → payment → policy → claims. Every step is connected.</p>
        </div>
        <div className="grid grid-cols-2 gap-3">
          {[
            [HeartPulse, `${plans.length || 4} plans`, 'from 3 insurers'],
            [Building2, '11,500', 'network hospitals'],
          ].map(([Icon, v, l]) => {
            const I = Icon as typeof Star
            return (
              <div key={l as string} className="rounded-2xl bg-dark-2 p-4">
                <I size={20} className="text-lime" />
                <strong className="mt-3 block text-2xl font-medium">{v as string}</strong>
                <span className="text-[13px] text-[#8b8b94]">{l as string}</span>
              </div>
            )
          })}
        </div>
      </section>
    </div>
  )
}
