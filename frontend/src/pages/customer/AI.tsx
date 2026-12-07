import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowUp, BookOpen, Bot, CheckCircle2, CircleSlash, FileText, GitCompare, RotateCcw, SearchX, Sparkles, User, WifiOff } from 'lucide-react'
import { askAdvisor, type AdvisorReply, type Recommendation, type Requirements } from '@/services/advisor'
import { askKnowledge, errorText, listPlans, membersOf, myPolicies, type AskAnswer } from '@/services/api'
import { DEFAULT_QUOTE, store, useApp } from '@/store/app'
import { useAsync } from '@/hooks/useAsync'
import { PageHead, SimBadge } from '@/components/ui'
import { cx, date, inr, lakh } from '@/utils/format'

type Msg<T> = { id: number; role: 'user' | 'ai'; text: string; data?: T; pending?: boolean }

const DISCLAIMER = 'AI answers are for guidance only. The policy wording is the final reference; premiums come from the rating engine.'

function ChatShell({ children, onSend, busy, placeholder, suggestions }: { children: ReactNode; onSend: (t: string) => void; busy: boolean; placeholder: string; suggestions: string[] }) {
  const [text, setText] = useState('')
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [children])
  const send = (t: string) => {
    if (!t.trim() || busy) return
    onSend(t.trim())
    setText('')
  }
  return (
    <section className="card flex min-h-[620px] flex-col !p-0">
      <div className="flex-1 space-y-4 overflow-y-auto p-[clamp(16px,2vw,26px)]" style={{ maxHeight: 'calc(100vh - 290px)', minHeight: 420 }}>
        {children}
        <div ref={end} />
      </div>
      <div className="border-t border-surface-3 p-3 sm:p-4">
        <div className="mb-2.5 flex gap-1.5 overflow-x-auto [scrollbar-width:none]">
          {suggestions.map((s) => <button key={s} disabled={busy} onClick={() => send(s)} className="chip h-8 flex-none px-3 hover:bg-surface-3">{s}</button>)}
        </div>
        <form onSubmit={(e) => { e.preventDefault(); send(text) }} className="flex items-center gap-2 rounded-full border border-line bg-surface p-1.5 pl-4 focus-within:border-ink">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} className="min-w-0 flex-1 border-0 bg-transparent text-[14.5px] outline-none" aria-label="Message" />
          <button className="grid h-10 w-10 flex-none place-items-center rounded-full bg-ink text-lime disabled:opacity-40" disabled={busy || !text.trim()} aria-label="Send"><ArrowUp size={18} /></button>
        </form>
        <div className="mt-2 text-center text-[11.5px] text-muted">{DISCLAIMER}</div>
      </div>
    </section>
  )
}

function Bubble({ role, children, pending }: { role: 'user' | 'ai'; children: ReactNode; pending?: boolean }) {
  return (
    <div className={cx('flex animate-rise gap-2.5', role === 'user' && 'flex-row-reverse')}>
      <span className={cx('grid h-8 w-8 flex-none place-items-center rounded-full', role === 'ai' ? 'bg-ink text-lime' : 'bg-lavender text-ink')}>{role === 'ai' ? <Bot size={16} /> : <User size={16} />}</span>
      <div className={cx('min-w-0 max-w-[min(680px,88%)] rounded-[20px] px-4 py-3 text-[14.5px]', role === 'ai' ? 'rounded-tl-md bg-surface-2' : 'rounded-tr-md bg-ink text-white')}>
        {pending ? <span className="flex items-center gap-1 py-1.5" aria-label="Thinking">{[0, 1, 2].map((i) => <i key={i} className="h-2 w-2 animate-bounce rounded-full bg-muted" style={{ animationDelay: `${i * 120}ms` }} />)}</span> : children}
      </div>
    </div>
  )
}

// ================= AI-A: Plan Advisor =================
export function PlanAdvisor() {
  const navigate = useNavigate()
  const [msgs, setMsgs] = useState<Msg<AdvisorReply>[]>([
    { id: 0, role: 'ai', text: 'Hi! I’m the SecureShield Plan Advisor. Tell me who you want to cover, your age, your budget and anything you care about (maternity, no co-pay, any room…).' },
  ])
  const [req, setReq] = useState<Requirements>({})
  const [busy, setBusy] = useState(false)

  const send = async (text: string) => {
    const id = Date.now()
    setMsgs((m) => [...m, { id, role: 'user', text }, { id: id + 1, role: 'ai', text: '', pending: true }])
    setBusy(true)
    try {
      const reply = await askAdvisor(text, req)
      setReq(reply.requirements)
      setMsgs((m) => m.map((x) => (x.id === id + 1 ? { id: id + 1, role: 'ai', text: reply.text, data: reply } : x)))
    } catch (e) {
      setMsgs((m) => m.map((x) => (x.id === id + 1 ? { id: id + 1, role: 'ai', text: `I couldn't fetch plan prices right now. ${errorText(e)}` } : x)))
    } finally {
      setBusy(false)
    }
  }
  const quote = (rec: Recommendation, reply: AdvisorReply) => {
    const input = reply.input!
    store.setQuoteInput(input)
    store.setDraft({ planId: rec.plan.id, planName: rec.plan.name, cover: input.cover, members: membersOf(input), addons: [] })
    navigate('/app/quote')
  }
  const compareAll = (reply: AdvisorReply) => {
    store.setQuoteInput(reply.input!)
    store.setCompare(reply.recommendations.map((r) => r.plan.id))
    navigate('/compare')
  }
  const reset = () => { setReq({}); setMsgs((m) => [m[0]]) }

  const chips: [string, string | undefined][] = [
    ['Your age', req.age ? `${req.age} yrs` : undefined],
    ['Spouse', req.spouse == null ? undefined : req.spouse ? `Yes${req.spouseAge ? `, ${req.spouseAge}` : ''}` : 'No'],
    ['Children', req.children != null ? String(req.children) : undefined],
    ['Budget', req.budget ? inr(req.budget) : undefined],
    ['Cover', req.cover ? lakh(req.cover) : undefined],
    ['Maternity', req.maternity ? 'Required' : undefined],
    ['Co-pay', req.noCopay ? 'None wanted' : undefined],
    ['Room', req.anyRoom ? 'Any room' : undefined],
  ]

  return (
    <div>
      <PageHead title="AI Plan Advisor" sub="Plan recommendations for your family, age and budget." actions={<><SimBadge>Rules-based · live prices</SimBadge><button className="btn btn-light btn-sm" onClick={reset}><RotateCcw size={15} /> New chat</button></>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <ChatShell onSend={send} busy={busy} placeholder="e.g. Me and my wife, I'm 34, one kid, budget 25k, want maternity"
          suggestions={['Couple, I am 32, 1 kid, budget 25k, maternity', 'Just me, 28 years, under 10k', 'I am 45, wife, 2 kids, 20 lakh cover, no co-pay', 'I am 70, need cover']}>
          {msgs.map((m) => (
            <div key={m.id} className="grid gap-3">
              <Bubble role={m.role} pending={m.pending}>
                {m.data?.kind === 'no_match' && <span className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-[#a86500]"><CircleSlash size={15} /> No match</span>}
                {m.data?.kind === 'clarify' && <span className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-lavender-ink"><Sparkles size={14} /> Clarifying question</span>}
                {m.text}
              </Bubble>
              {m.data?.kind === 'recommend' && (
                <div className="grid gap-3 pl-10">
                  {m.data.recommendations.map((r) => (
                    <article key={r.plan.id} className={cx('grid gap-3 rounded-[20px] border p-4', r.rank === 1 ? 'border-ink' : 'border-line')}>
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="flex items-center gap-2.5">
                          <span className={cx('grid h-8 w-8 place-items-center rounded-full text-sm font-bold', r.rank === 1 ? 'bg-lime' : 'bg-surface-2')}>#{r.rank}</span>
                          <div><b className="text-[16px]">{r.plan.name}</b><div className="text-[12.5px] text-muted">{r.plan.insurer} · {lakh(m.data!.input!.cover)} cover</div></div>
                        </div>
                        <div className="text-right">
                          <strong className="block text-xl font-semibold tabular-nums">{inr(r.premium)}<span className="text-xs font-medium text-muted">/yr</span></strong>
                          {r.withinBudget === true && <span className="status status-green">Within budget</span>}
                          {r.withinBudget === false && <span className="status status-red">Above budget by {inr(r.premium - (req.budget ?? 0))}</span>}
                        </div>
                      </div>
                      <ul className="grid gap-1 text-[13.5px]">{r.reasons.map((x) => <li key={x} className="flex items-start gap-2"><CheckCircle2 size={15} className="mt-0.5 flex-none text-[#3f7a12]" /> {x}</li>)}</ul>
                      <div className="flex flex-wrap gap-2">
                        <button className="btn btn-dark btn-xs" onClick={() => quote(r, m.data!)}>Get quote</button>
                        <Link to={`/plans/${r.plan.id}`} className="btn btn-light btn-xs">Details</Link>
                      </div>
                    </article>
                  ))}
                  {m.data.recommendations.length > 1 && <button className="btn btn-light btn-sm w-fit" onClick={() => compareAll(m.data!)}><GitCompare size={15} /> Compare these {m.data.recommendations.length}</button>}
                </div>
              )}
            </div>
          ))}
        </ChatShell>
        <aside className="card h-fit">
          <div className="card-head"><h3 className="card-title"><span className="card-icon"><Sparkles size={17} /></span>What I understood</h3></div>
          <ul className="grid gap-2">
            {chips.map(([k, v]) => (
              <li key={k} className="flex items-center justify-between rounded-xl bg-surface-2 px-3 py-2.5 text-sm"><span className="text-muted">{k}</span><b className={cx(!v && 'font-medium text-muted')}>{v ?? '—'}</b></li>
            ))}
          </ul>
          <p className="hint mt-3">Premiums come from the server's rating engine, the same one used across the site, before the 5% online discount.</p>
        </aside>
      </div>
    </div>
  )
}

// ================= AI-B: Ask SecureShield =================
type AskData = AskAnswer & { status: 'OK' | 'NOT_FOUND' | 'UNAVAILABLE' }

export function AskSecureShield() {
  const user = useApp((s) => s.user)
  const [params] = useSearchParams()
  const plans = useAsync(() => listPlans(DEFAULT_QUOTE), [])
  const policies = useAsync(() => (user?.role === 'CUSTOMER' ? myPolicies() : Promise.resolve({ policies: [] })), [user?.id])
  const mine = (policies.data?.policies ?? []).filter((p) => p.status === 'Active')
  const [planId, setPlanId] = useState(params.get('plan') ?? '')
  const [busy, setBusy] = useState(false)
  const [msgs, setMsgs] = useState<Msg<AskData>[]>([
    { id: 0, role: 'ai', text: 'Ask me about your policy — waiting periods, room rent, co-payment, maternity, claims. I answer only from approved policy documents and show my sources.' },
  ])
  const selected = planId || mine[0]?.planId || ''

  const send = async (text: string) => {
    const id = Date.now()
    setMsgs((m) => [...m, { id, role: 'user', text }, { id: id + 1, role: 'ai', text: '', pending: true }])
    setBusy(true)
    let data: AskData
    try {
      const r = await askKnowledge(text, selected || null)
      data = { ...r, status: r.fallback ? 'UNAVAILABLE' : r.notFound || !r.sources?.length ? 'NOT_FOUND' : 'OK' }
    } catch (e) {
      const status = (e as { status?: number }).status
      data = {
        status: 'UNAVAILABLE',
        answer: status === 404
          ? 'The knowledge assistant is not switched on yet on this server. Please check the policy wording on the plan page, or contact support.'
          : `The assistant is temporarily unavailable. ${errorText(e)}`,
      }
    }
    setMsgs((m) => m.map((x) => (x.id === id + 1 ? { id: id + 1, role: 'ai', text: data.answer, data } : x)))
    setBusy(false)
  }

  return (
    <div>
      <PageHead title="Ask SecureShield" sub="Policy knowledge assistant with cited sources." actions={<SimBadge>Answers from approved documents</SimBadge>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <ChatShell onSend={send} busy={busy} placeholder="Ask about waiting periods, room rent, maternity…"
          suggestions={['Is maternity covered?', 'What is the room rent limit?', 'What is the co-payment?', 'Waiting period for pre-existing diseases', 'How do I file a cashless claim?', 'Can I cancel in the free-look period?']}>
          {msgs.map((m) => (
            <Bubble key={m.id} role={m.role} pending={m.pending}>
              {m.data?.status === 'UNAVAILABLE' && <span className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-[#c0262d]"><WifiOff size={15} /> Assistant unavailable</span>}
              {m.data?.status === 'NOT_FOUND' && <span className="mb-1.5 flex items-center gap-1.5 text-[13px] font-bold text-[#a86500]"><SearchX size={15} /> Information not found</span>}
              <p className="whitespace-pre-line">{m.text}</p>
              {m.data?.status === 'OK' && (
                <div className="mt-3 grid gap-2">
                  {m.data.confidence != null && <span className="status status-green w-fit">Confidence: {String(m.data.confidence)}</span>}
                  {m.data.sources!.map((c, i) => (
                    <div key={i} className="rounded-2xl border border-line bg-white p-3 text-[13px]">
                      <div className="flex flex-wrap items-center gap-1.5 font-semibold"><FileText size={14} /> {c.title ?? 'Policy document'} {c.version && <span className="chip h-[22px]">{c.version}</span>}</div>
                      {(c.section || c.effectiveDate) && <div className="mt-0.5 text-muted">{c.section}{c.effectiveDate ? ` · effective ${date(c.effectiveDate)}` : ''}</div>}
                      {c.excerpt && <blockquote className="mt-2 border-l-2 border-lavender pl-2.5 italic text-ink-2">{c.excerpt}</blockquote>}
                    </div>
                  ))}
                </div>
              )}
            </Bubble>
          ))}
        </ChatShell>
        <aside className="grid h-fit gap-4">
          <section className="card">
            <div className="card-head"><h3 className="card-title"><span className="card-icon"><BookOpen size={17} /></span>Ask about</h3></div>
            <label className="field">
              <span className="label">Plan / policy</span>
              <select className="input" value={selected} onChange={(e) => setPlanId(e.target.value)}>
                <option value="">All plans</option>
                {mine.length > 0 && <optgroup label="My policies">{mine.map((p) => <option key={p.id} value={p.planId}>{p.planName} · {p.policyNo}</option>)}</optgroup>}
                <optgroup label="Plans">{(plans.data?.plans ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>
              </select>
            </label>
            <p className="hint mt-2">Only the wording version in force is searched. Superseded versions are ignored.</p>
          </section>
        </aside>
      </div>
    </div>
  )
}
