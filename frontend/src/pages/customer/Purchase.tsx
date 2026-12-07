import { useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import {
  AlertOctagon, ArrowLeft, ArrowRight, BadgeIndianRupee, Building, CalendarCheck2, Check, CheckCircle2, CircleAlert, CreditCard, FileText,
  Hourglass, Landmark, Loader2, Plus, RefreshCcw, ShieldCheck, Smartphone, XCircle,
} from 'lucide-react'
import type { Cover, PaymentResult, QuoteInput, QuoteMember } from '@/types'
import {
  createProposal, fullError, getPolicy, getProposal, getQuote, listAddons, membersOf, pay, previewQuote, receipt, saveQuote, type PayBody,
} from '@/services/api'
import { store, useApp } from '@/store/app'
import { useAsync } from '@/hooks/useAsync'
import { BreakdownTable, MembersSummary, QuoteInputs, describeMembers } from '@/components/insurance'
import { Alert, Card, Empty, Field, PURCHASE_STEPS, PageHead, SimBadge, Spinner, Status, Stepper, useToast } from '@/components/ui'
import { ageFromDob, cx, date, inr, lakh } from '@/utils/format'

const toInput = (members: QuoteMember[], cover: Cover, pin: string): QuoteInput => ({
  selfAge: members.find((m) => m.relationship === 'self')?.age ?? 30,
  spouseAge: members.find((m) => m.relationship === 'spouse')?.age ?? null,
  childAges: members.filter((m) => m.relationship === 'child').map((m) => m.age),
  cover,
  pin,
})
const relLabel = (r: string) => (r === 'self' ? 'Self' : r === 'spouse' ? 'Spouse' : 'Child')

// ================= Premium breakdown =================
export function PremiumBreakdownPage() {
  const draft = useApp((s) => s.draft)
  const pin = useApp((s) => s.quoteInput.pin)
  const user = useApp((s) => s.user)!
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const addons = useAsync(listAddons, [])
  const preview = useAsync(
    () => (draft ? previewQuote(draft.planId, draft.cover, draft.members, draft.addons) : Promise.resolve(null)),
    [JSON.stringify(draft)],
  )
  if (!draft) return (
    <>
      <PageHead title="Premium breakdown" />
      <Card><Empty icon={BadgeIndianRupee} title="No quote in progress" text="Pick a plan and click “Get quote” to see a full premium breakdown." action={<Link to="/plans" className="btn btn-dark btn-sm">Explore plans</Link>} /></Card>
    </>
  )
  const update = (patch: Partial<typeof draft>) => store.setDraft({ ...draft, ...patch })
  const b = preview.data?.breakdown

  const proceed = async () => {
    setErr('')
    setBusy(true)
    try {
      const q = await saveQuote(draft.planId, draft.cover, draft.members, draft.addons)
      navigate(`/app/proposal/${encodeURIComponent(q.quoteRef)}`)
    } catch (e) {
      setErr(fullError(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="card mb-4 !py-4"><Stepper steps={PURCHASE_STEPS} current={0} /></div>
      <PageHead title="Premium breakdown" sub={<>{draft.planName} · <MembersSummary members={draft.members} cover={draft.cover} /></>} actions={<Link to={`/plans/${draft.planId}`} className="btn btn-light btn-sm"><ArrowLeft size={16} /> Plan details</Link>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="grid min-w-0 content-start gap-4">
          <Card title="Who's covered" icon={ShieldCheck}>
            <QuoteInputs
              value={toInput(draft.members, draft.cover, pin)}
              onChange={(i) => {
                store.setQuoteInput(i)
                update({ cover: i.cover, members: membersOf(i) })
              }}
              dense
            />
            <p className="hint mt-3">Use exact ages: the proposal checks them against each member's date of birth.</p>
          </Card>
          <Card title="Optional add-ons" icon={Plus}>
            {addons.error && <Alert tone="error">{addons.error}</Alert>}
            <div className="grid gap-2.5 md:grid-cols-3">
              {(addons.data?.addons ?? []).map((a) => {
                const on = draft.addons.includes(a.code)
                return (
                  <button key={a.code} onClick={() => update({ addons: on ? draft.addons.filter((x) => x !== a.code) : [...draft.addons, a.code] })} className={cx('flex items-start gap-3 rounded-2xl border p-4 text-left transition', on ? 'border-ink bg-surface-2' : 'border-line hover:border-[#c9c9d1]')} aria-pressed={on}>
                    <span className={cx('mt-0.5 grid h-5 w-5 flex-none place-items-center rounded-md border', on ? 'border-ink bg-ink text-lime' : 'border-line')}>{on && <Check size={13} strokeWidth={3} />}</span>
                    <span className="min-w-0 flex-1"><span className="block font-semibold">{a.name}</span><span className="text-[13px] text-muted">+{inr(a.price)} a year</span></span>
                  </button>
                )
              })}
            </div>
          </Card>
          <Card title="How we calculate" icon={FileText}>
            <ol className="grid gap-2 text-sm text-ink-2">
              <li>1. Start with the plan's base rate for the chosen cover ({lakh(draft.cover)}).</li>
              <li>2. Multiply by the <b>family factor</b> for who is covered{b ? ` (${b.familyType}: ${b.familyFactor}×)` : ''}.</li>
              <li>3. Multiply by the <b>age-band factor</b> of the eldest member{b ? ` (${b.eldestAge} years: ${b.ageFactor}×)` : ''}.</li>
              <li>4. Subtract the online discount, add optional covers, then taxes. Rounded to the rupee.</li>
            </ol>
          </Card>
        </div>
        <aside className="card h-fit xl:sticky xl:top-24">
          <div className="card-head"><h3 className="card-title">{draft.planName}</h3><span className="chip">{lakh(draft.cover)}</span></div>
          {preview.error ? <Alert tone="error">{preview.error}</Alert> : b ? <div className={cx(preview.loading && 'opacity-60')}><BreakdownTable b={b} /></div> : <Spinner label="Calculating premium…" />}
          {user.kycStatus !== 'VERIFIED' && <Alert tone="warn" className="mt-4">Your KYC is pending. You can continue; it is checked before the policy is issued.</Alert>}
          {err && <Alert tone="error" className="mt-4">{err}</Alert>}
          <button className="btn btn-dark mt-4 w-full" disabled={busy || !b || !!preview.error} onClick={proceed}>{busy ? <Loader2 size={17} className="animate-spin" /> : null} Save quote & continue <ArrowRight size={17} /></button>
          <p className="hint mt-2 text-center">Saved quotes are valid for 7 days. Underwriting may change the outcome.</p>
        </aside>
      </div>
    </div>
  )
}

// ================= Proposal & health declaration =================
type MemberForm = { relationship: string; age: number; name: string; dob: string; has_condition: boolean; condition_details: string; condition_since: string }

export function ProposalPage() {
  const { ref = '' } = useParams()
  const user = useApp((s) => s.user)!
  const navigate = useNavigate()
  const toast = useToast()
  const quote = useAsync(() => getQuote(ref), [ref])
  const [members, setMembers] = useState<MemberForm[] | null>(null)
  const [section, setSection] = useState(0)
  const [nominee, setNominee] = useState({ name: '', relationship: 'spouse' })
  const [address, setAddress] = useState('')
  const [pinCode, setPinCode] = useState(user.pinCode ?? '')
  const [declaration, setDeclaration] = useState(false)
  const [wordingRead, setWordingRead] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [busy, setBusy] = useState(false)

  if (quote.loading && !quote.data) return <Spinner label="Loading your quote…" />
  if (quote.error || !quote.data) return <Card><Empty title="Quote not found" text={quote.error} action={<Link to="/app/quote" className="btn btn-dark btn-sm">Back to quote</Link>} /></Card>
  const q = quote.data
  if (q.expired) return <Card><Empty icon={Hourglass} title="This quote has expired" text="Quotes are valid for 7 days. Get a fresh quote to continue." action={<Link to="/plans" className="btn btn-dark btn-sm">Get a new quote</Link>} /></Card>

  const ms: MemberForm[] = members ?? q.members.map((m) => {
    const isMe = m.relationship === 'self' && user.age === m.age
    return { relationship: m.relationship, age: m.age, name: isMe ? user.fullName ?? '' : m.name ?? '', dob: isMe && user.dob ? user.dob : '', has_condition: false, condition_details: '', condition_since: '' }
  })
  const upd = (i: number, patch: Partial<MemberForm>) => setMembers(ms.map((m, j) => (j === i ? { ...m, ...patch } : m)))
  const SECTIONS = ['Insured members', 'Health declaration', 'Nominee & address', 'Review & submit']

  const check = (s: number) => {
    const e: string[] = []
    if (s === 0) ms.forEach((m, i) => {
      const who = m.name || `Member ${i + 1}`
      if (!m.name.trim()) e.push(`Member ${i + 1}: enter the full name.`)
      if (!m.dob) e.push(`${who}: enter the date of birth.`)
      else if (ageFromDob(m.dob) !== m.age) e.push(`${who}: the date of birth gives age ${ageFromDob(m.dob)}, but the quote is for age ${m.age}. Re-quote with the right age.`)
    })
    if (s === 1) ms.forEach((m) => { if (m.has_condition && !m.condition_details.trim()) e.push(`${m.name}: describe the declared condition.`) })
    if (s === 2) {
      if (!nominee.name.trim()) e.push('Enter the nominee name.')
      if (address.trim().length < 5) e.push('Enter the communication address.')
      if (!/^\d{6}$/.test(pinCode)) e.push('PIN code must be 6 digits.')
    }
    if (s === 3) {
      if (!declaration) e.push('Please confirm the information is true and complete.')
      if (!wordingRead) e.push('Please confirm you have read the policy wording.')
    }
    setErrors(e)
    return !e.length
  }

  const submit = async () => {
    for (const s of [0, 1, 2, 3]) if (!check(s)) return setSection(s)
    setBusy(true)
    try {
      const p = await createProposal({
        quote_ref: q.quoteRef,
        members: ms.map((m) => ({ name: m.name.trim(), dob: m.dob, relationship: m.relationship, has_condition: m.has_condition, condition_details: m.has_condition ? m.condition_details.trim() : null, condition_since: m.has_condition && m.condition_since ? m.condition_since : null })),
        nominee: { name: nominee.name.trim(), relationship: nominee.relationship, share: 100 },
        address: address.trim(),
        pin_code: pinCode,
        declaration_true: declaration,
        wording_read: wordingRead,
      })
      toast('Proposal submitted')
      navigate(`/app/underwriting/${p.id}`)
    } catch (e) {
      setErrors([fullError(e, 'Could not submit the proposal.')])
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="card mb-4 !py-4"><Stepper steps={PURCHASE_STEPS} current={1} /></div>
      <PageHead title="Proposal & health declaration" sub={`${q.planName} · ${lakh(q.sumInsured)} · quote ${q.quoteRef} · ${inr(q.total)}`} />
      <div className="grid gap-4 xl:grid-cols-[240px_minmax(0,1fr)]">
        <nav className="card grid h-fit gap-1 !p-3">
          {SECTIONS.map((s, i) => (
            <button key={s} onClick={() => (i <= section || check(section)) && setSection(i)} className={cx('flex items-center gap-2.5 rounded-full px-3 py-2.5 text-left text-sm font-semibold transition', i === section ? 'bg-ink text-white' : 'text-ink-2 hover:bg-surface-2')}>
              <span className={cx('grid h-6 w-6 place-items-center rounded-full text-xs', i === section ? 'bg-lime text-ink' : i < section ? 'bg-ink text-lime' : 'bg-surface-3')}>{i < section ? <Check size={12} strokeWidth={3} /> : i + 1}</span>{s}
            </button>
          ))}
        </nav>
        <div className="grid min-w-0 content-start gap-4">
          {section === 0 && (
            <Card title="Insured members">
              <div className="grid gap-3">
                {ms.map((m, i) => (
                  <div key={i} className="grid items-end gap-3 rounded-2xl bg-surface-2 p-4 sm:grid-cols-[120px_1.6fr_1fr]">
                    <div className="grid gap-1"><span className="label">Relationship</span><span className="font-semibold">{relLabel(m.relationship)} · {m.age} yrs</span></div>
                    <Field label="Full name"><input className="input" value={m.name} onChange={(e) => upd(i, { name: e.target.value })} /></Field>
                    <Field label="Date of birth"><input className="input" type="date" value={m.dob} onChange={(e) => upd(i, { dob: e.target.value })} max={new Date().toISOString().slice(0, 10)} /></Field>
                  </div>
                ))}
              </div>
              <p className="hint mt-3">Members and ages come from your quote ({describeMembers(q.members)}). To change them, go back and re-quote.</p>
            </Card>
          )}
          {section === 1 && (
            <Card title="Health declaration" action={<SimBadge>Rules-based underwriting</SimBadge>}>
              <Alert tone="info" className="mb-4">Declare honestly. Non-disclosure can lead to claim rejection. A serious condition (cancer, heart, kidney…) in the last 5 years is referred to an underwriter.</Alert>
              <div className="grid gap-3">
                {ms.map((m, i) => (
                  <div key={i} className="grid gap-3 rounded-2xl bg-surface-2 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong>{m.name || relLabel(m.relationship)} <span className="font-medium text-muted">· {relLabel(m.relationship)}, {m.age}</span></strong>
                      <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" className="h-4 w-4 accent-ink" checked={m.has_condition} onChange={(e) => upd(i, { has_condition: e.target.checked })} /> Has a pre-existing condition</label>
                    </div>
                    {m.has_condition && (
                      <div className="grid gap-3 sm:grid-cols-[1.6fr_1fr]">
                        <Field label="Condition details"><input className="input" value={m.condition_details} onChange={(e) => upd(i, { condition_details: e.target.value })} placeholder="e.g. Type 2 diabetes, on medication" /></Field>
                        <Field label="Diagnosed since (optional)"><input className="input" type="date" value={m.condition_since} onChange={(e) => upd(i, { condition_since: e.target.value })} max={new Date().toISOString().slice(0, 10)} /></Field>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}
          {section === 2 && (
            <>
              <Card title="Nominee">
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Nominee name" className="sm:col-span-2"><input className="input" value={nominee.name} onChange={(e) => setNominee({ ...nominee, name: e.target.value })} /></Field>
                  <Field label="Relationship"><select className="input" value={nominee.relationship} onChange={(e) => setNominee({ ...nominee, relationship: e.target.value })}>{['spouse', 'father', 'mother', 'son', 'daughter', 'sibling'].map((r) => <option key={r} value={r}>{r[0].toUpperCase() + r.slice(1)}</option>)}</select></Field>
                </div>
                <p className="hint mt-2">A single nominee receives a 100% share.</p>
              </Card>
              <Card title="Communication address">
                <div className="grid gap-3 sm:grid-cols-[1fr_160px]">
                  <Field label="Address"><input className="input" value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Flat, building, street, city" /></Field>
                  <Field label="PIN code"><input className="input" maxLength={6} inputMode="numeric" value={pinCode} onChange={(e) => setPinCode(e.target.value.replace(/\D/g, ''))} /></Field>
                </div>
              </Card>
            </>
          )}
          {section === 3 && (
            <Card title="Review your proposal">
              <div className="grid gap-4 lg:grid-cols-2">
                <dl className="grid content-start gap-2 rounded-2xl bg-surface-2 p-4 text-sm">
                  {[
                    ['Proposer', user.fullName ?? user.email], ['PAN', user.panMasked ?? '—'], ['Plan', q.planName], ['Sum insured', lakh(q.sumInsured)],
                    ['Premium', inr(q.total)], ['Nominee', `${nominee.name} (${nominee.relationship})`], ['Address', `${address}, ${pinCode}`],
                  ].map(([k, v]) => <div key={k} className="flex justify-between gap-4"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold">{v}</dd></div>)}
                </dl>
                <div className="table-wrap"><table className="tbl"><thead><tr><th>Member</th><th>Date of birth</th><th>Declared condition</th></tr></thead><tbody>
                  {ms.map((m, i) => <tr key={i}><td><b>{m.name}</b><div className="text-xs text-muted">{relLabel(m.relationship)}, {m.age}</div></td><td>{m.dob ? date(m.dob) : '—'}</td><td className="whitespace-normal">{m.has_condition ? m.condition_details : 'None'}</td></tr>)}
                </tbody></table></div>
              </div>
              <div className="mt-4 grid gap-2">
                <label className="flex items-start gap-2.5 rounded-2xl border border-line p-4 text-sm">
                  <input type="checkbox" className="mt-0.5 h-4 w-4 accent-ink" checked={declaration} onChange={(e) => setDeclaration(e.target.checked)} />
                  <span>I declare that the information provided is true and complete, and I understand that non-disclosure may lead to repudiation of claims.</span>
                </label>
                <label className="flex items-start gap-2.5 rounded-2xl border border-line p-4 text-sm">
                  <input type="checkbox" className="mt-0.5 h-4 w-4 accent-ink" checked={wordingRead} onChange={(e) => setWordingRead(e.target.checked)} />
                  <span>I have read the policy wording, including waiting periods and exclusions.</span>
                </label>
              </div>
            </Card>
          )}
          {errors.length > 0 && <Alert tone="error"><ul className="grid gap-0.5">{errors.map((e) => <li key={e}>{e}</li>)}</ul></Alert>}
          <div className="flex justify-between gap-3">
            <button className="btn btn-light" onClick={() => (section ? setSection(section - 1) : navigate('/app/quote'))}><ArrowLeft size={16} /> Back</button>
            {section < 3 ? (
              <button className="btn btn-dark" onClick={() => check(section) && setSection(section + 1)}>Continue <ArrowRight size={16} /></button>
            ) : (
              <button className="btn btn-dark" disabled={busy} onClick={submit}>{busy ? <Loader2 size={17} className="animate-spin" /> : <ShieldCheck size={16} />} Submit for underwriting</button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

// ================= Underwriting =================
export function UnderwritingPage() {
  const { id = '' } = useParams()
  const { data: p, error, loading } = useAsync(() => getProposal(id), [id])
  if (loading && !p) return <Card><Spinner label="Running underwriting rules on your health declaration…" className="py-20" /></Card>
  if (error || !p) return <Card><Empty title="Proposal not found" text={error} action={<Link to="/app" className="btn btn-dark btn-sm">Dashboard</Link>} /></Card>
  const view = {
    ACCEPTED: { icon: CheckCircle2, tone: 'bg-lime', title: 'Accepted', text: 'Your proposal is accepted at standard terms. You can proceed to payment.' },
    REFERRED: { icon: Hourglass, tone: 'bg-[#fff4dc] text-[#a86500]', title: 'Referred for review', text: 'An underwriter needs to review your proposal. Payment unlocks only after acceptance.' },
    DECLINED: { icon: XCircle, tone: 'bg-[#fdecec] text-[#c0262d]', title: 'Declined', text: 'We’re unable to offer this plan based on the declared information. You may explore other plans.' },
  }[p.status]

  return (
    <div>
      <div className="card mb-4 !py-4"><Stepper steps={PURCHASE_STEPS} current={p.canPay ? 3 : 2} /></div>
      <PageHead title="Underwriting result" sub={`Proposal #${p.id} · quote ${p.quoteRef}`} actions={<SimBadge>Rules engine on the server</SimBadge>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Card>
          <div className="grid gap-5">
            <div className="flex flex-wrap items-center gap-4">
              <span className={cx('grid h-16 w-16 place-items-center rounded-full', view.tone)}><view.icon size={30} /></span>
              <div><Status value={p.status} /><h2 className="mt-1 text-[28px] font-medium tracking-[-0.03em]">{view.title}</h2></div>
            </div>
            <p className="text-ink-2">{view.text}</p>
            <div>
              <h3 className="mb-2 font-semibold">Reasons</h3>
              <ul className="grid gap-2">{p.reasons.map((r) => <li key={r} className="flex items-start gap-2.5 rounded-2xl bg-surface-2 p-3.5 text-sm"><CircleAlert size={16} className="mt-0.5 flex-none text-muted" /> {r}</li>)}</ul>
            </div>
            {p.checks.length > 0 && (
              <div>
                <h3 className="mb-2 font-semibold">Checks passed</h3>
                <ul className="grid gap-1.5">{p.checks.map((c) => <li key={c} className="flex items-start gap-2 text-sm"><Check size={16} className="mt-0.5 flex-none text-[#3f7a12]" /> {c}</li>)}</ul>
              </div>
            )}
            <div className="flex flex-wrap gap-2.5">
              {p.canPay && <Link to={`/app/payment/${p.id}`} className="btn btn-dark">Proceed to payment <ArrowRight size={16} /></Link>}
              {!p.canPay && <Link to="/plans" className="btn btn-dark">Explore other plans</Link>}
              <Link to="/app" className="btn btn-light">Back to dashboard</Link>
            </div>
          </div>
        </Card>
        <Card title="Proposal summary">
          <dl className="grid gap-2.5 text-sm">
            {[['Premium', inr(p.total)], ['Members', p.members.map((m) => m.name).join(', ')], ['Nominee', `${p.nominee.name} (${p.nominee.relationship})`], ['Address', `${p.address}, ${p.pinCode}`]].map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold">{v}</dd></div>)}
          </dl>
        </Card>
      </div>
    </div>
  )
}

// ================= Payment =================
const newKey = () =>
  (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `pay-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`)

type Method = PayBody['method']
export function PaymentPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const { data: p, error, loading } = useAsync(() => getProposal(id), [id])
  const [method, setMethod] = useState<Method>('UPI')
  const [upi, setUpi] = useState('neha.kulkarni@okbank')
  const [card, setCard] = useState('4111 1111 1111 1111')
  const [bank, setBank] = useState('HDFC Bank')
  const [state, setState] = useState<'idle' | 'processing' | 'failed'>('idle')
  const [err, setErr] = useState('')
  // One Idempotency-Key per attempt: re-clicks reuse it, a retry after a failure gets a new one.
  const [key, setKey] = useState(newKey)
  const [attempts, setAttempts] = useState<PaymentResult[]>([])

  if (loading && !p) return <Spinner />
  if (error || !p) return <Card><Empty title="Proposal not found" text={error} /></Card>
  if (!p.canPay) return (
    <Card><Empty icon={AlertOctagon} title="Payment not available" text={`Only accepted proposals can be paid. This proposal is ${p.status.toLowerCase()}.`} action={<Link to={`/app/underwriting/${p.id}`} className="btn btn-dark btn-sm">View underwriting</Link>} /></Card>
  )
  const digits = card.replace(/\s/g, '')
  const valid = method === 'UPI' ? /^[\w.-]+@[\w.-]+$/.test(upi) : method === 'CARD' ? /^\d{12,19}$/.test(digits) : !!bank

  const submit = async () => {
    setErr('')
    setState('processing')
    try {
      const r = await pay({ proposal_id: p.id, method, upi_id: method === 'UPI' ? upi : undefined, card_number: method === 'CARD' ? digits : undefined, bank: method === 'NETBANKING' ? bank : undefined }, key)
      setAttempts((a) => [r, ...a])
      if (r.status === 'SUCCESS') return navigate(`/app/confirmation/${r.paymentId}`, { replace: true })
      setErr(`${r.failureReason ?? 'The payment was declined.'} ${r.message ?? ''}`)
      setState('failed')
      setKey(newKey())
    } catch (e) {
      setErr(fullError(e, 'Payment failed.'))
      setState('failed')
      setKey(newKey())
    }
  }

  return (
    <div>
      <div className="card mb-4 !py-4"><Stepper steps={PURCHASE_STEPS} current={3} /></div>
      <PageHead title="Payment" sub={`Proposal #${p.id} · quote ${p.quoteRef}`} actions={<SimBadge>Sandbox payment — no money moves</SimBadge>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
        <Card>
          {state === 'processing' ? (
            <div className="grid place-items-center gap-3 py-16 text-center">
              <Loader2 size={34} className="animate-spin" />
              <strong className="text-lg">Processing {method === 'NETBANKING' ? 'net banking' : method.toLowerCase()} payment…</strong>
              <p className="text-sm text-muted">Do not refresh. Contacting the sandbox gateway.</p>
            </div>
          ) : (
            <>
              {state === 'failed' && (
                <Alert tone="error" className="mb-4"><b>Payment failed.</b> {err} <span className="block text-[12.5px] opacity-80">You can retry with the same or a different method.</span></Alert>
              )}
              <div className="mb-5 grid gap-2 sm:grid-cols-3">
                {([['UPI', Smartphone, 'UPI'], ['CARD', CreditCard, 'Credit / debit card'], ['NETBANKING', Landmark, 'Net banking']] as const).map(([m, Icon, l]) => (
                  <button key={m} onClick={() => { setMethod(m); setState('idle') }} className={cx('flex items-center gap-3 rounded-2xl border p-4 text-left font-semibold transition', method === m ? 'border-ink bg-ink text-white' : 'border-line hover:border-[#c9c9d1]')}>
                    <Icon size={20} className={method === m ? 'text-lime' : ''} /> {l}
                  </button>
                ))}
              </div>
              {method === 'UPI' && (
                <div className="grid gap-3">
                  <Field label="UPI ID" hint="A UPI ID starting with “fail” simulates a declined payment."><input className="input" value={upi} onChange={(e) => setUpi(e.target.value)} /></Field>
                  <div className="flex flex-wrap gap-2">{['neha.kulkarni@okbank', 'fail@okbank'].map((u) => <button key={u} className="chip h-8 px-3" onClick={() => setUpi(u)}>{u}</button>)}</div>
                </div>
              )}
              {method === 'CARD' && (
                <Field label="Card number" hint="Test cards: 4111 1111 1111 1111 succeeds, 4000 0000 0000 0002 is declined. Only the number is sent to the sandbox.">
                  <input className="input tabular-nums" value={card} maxLength={23} onChange={(e) => setCard(e.target.value.replace(/[^\d]/g, '').replace(/(.{4})/g, '$1 ').trim())} />
                </Field>
              )}
              {method === 'NETBANKING' && (
                <Field label="Select bank" hint="Choose “FAIL” to simulate a declined payment.">
                  <select className="input" value={bank} onChange={(e) => setBank(e.target.value)}>{['HDFC Bank', 'State Bank of India', 'ICICI Bank', 'FAIL'].map((b) => <option key={b}>{b}</option>)}</select>
                </Field>
              )}
              <button className="btn btn-dark mt-5 w-full" disabled={!valid} onClick={submit}>
                {state === 'failed' ? <><RefreshCcw size={16} /> Retry payment of {inr(p.total)}</> : <>Pay {inr(p.total)}</>}
              </button>
            </>
          )}
        </Card>
        <div className="grid content-start gap-4">
          <Card title="Order summary">
            <dl className="grid gap-2.5 text-sm">
              {[['Quote', p.quoteRef], ['Members', p.members.map((m) => m.name).join(', ')], ['Amount', inr(p.total)]].map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold">{v}</dd></div>)}
            </dl>
            <p className="hint mt-3">The amount is taken from your saved quote on the server.</p>
          </Card>
          {attempts.length > 0 && (
            <Card title="Payment attempts">
              <ul className="grid gap-2">{attempts.map((a) => <li key={a.paymentId} className="flex items-center justify-between gap-2 text-sm"><span><b>{a.method}</b> <span className="text-muted">· #{a.paymentId}</span></span><Status value={a.status} /></li>)}</ul>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}

// ================= Policy confirmation =================
export function ConfirmationPage() {
  const { id = '' } = useParams()
  const { data, error, loading } = useAsync(async () => {
    const r = await receipt(id)
    const policy = r.policy ? await getPolicy(r.policy.id) : null
    return { r, policy }
  }, [id])
  if (loading && !data) return <Spinner />
  if (error || !data) return <Card><Empty title="Receipt not found" text={error} /></Card>
  const { r, policy } = data
  if (r.status !== 'SUCCESS' || !r.policy) return <Navigate to="/app" replace />
  return (
    <div>
      <div className="card mb-4 !py-4"><Stepper steps={PURCHASE_STEPS} current={5} /></div>
      <section className="mb-4 grid animate-rise items-center gap-5 rounded-xl3 bg-lime p-[clamp(22px,3vw,44px)] md:grid-cols-[auto_1fr_auto]">
        <span className="grid h-16 w-16 place-items-center rounded-full bg-ink text-lime"><ShieldCheck size={30} /></span>
        <div>
          <h1 className="page-title">You're covered!</h1>
          <p className="mt-1 text-[#3f4a10]">Policy issued. Keep your policy number for claims and renewals.</p>
        </div>
        <div className="rounded-2xl bg-white/70 px-5 py-3"><span className="text-[12.5px] text-[#4d5a14]">Policy number</span><strong className="block text-lg tabular-nums">{r.policy.policyNo}</strong></div>
      </section>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Coverage" icon={ShieldCheck}>
          <dl className="grid gap-2.5 text-sm">
            {[['Plan', policy?.planName ?? '—'], ['Insurer', policy?.insurer ?? '—'], ['Sum insured', policy ? lakh(policy.sumInsured) : '—'], ['Members', policy?.members.map((m) => m.name).join(', ') ?? '—'], ['Wording', r.policy.wordingVersion]].map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted">{k}</dt><dd className="text-right font-semibold">{v}</dd></div>)}
          </dl>
        </Card>
        <Card title="Validity" icon={CalendarCheck2}>
          <dl className="grid gap-2.5 text-sm">
            {[['Start date', date(r.policy.startDate)], ['End date', date(r.policy.endDate)], ['Free-look period ends', date(r.policy.freeLookEnd)]].map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
          </dl>
          <p className="hint mt-3">You can cancel within the free-look period for a refund, less the risk premium for the days in force.</p>
        </Card>
        <Card title="Premium paid" icon={Building}>
          <strong className="kpi">{inr(r.policy.premiumPaid)}</strong>
          <p className="mt-1 text-sm text-muted">{r.method} · payment #{r.paymentId}{r.paidAt ? ` · ${date(r.paidAt)}` : ''}</p>
        </Card>
      </div>
      <div className="mt-4 flex flex-wrap gap-2.5">
        <Link to="/app/policies" className="btn btn-dark"><FileText size={16} /> Go to My Policies</Link>
        <Link to="/app" className="btn btn-light">Dashboard</Link>
      </div>
    </div>
  )
}
