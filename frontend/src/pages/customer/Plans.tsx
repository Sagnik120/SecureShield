import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, Check, GitCompare, MessageSquareText, Minus, Plus, SlidersHorizontal, Star, X } from 'lucide-react'
import { COVERS, type Plan } from '@/types'
import { comparePlans, listPlans, membersOf, type PlanSort } from '@/services/api'
import { store, useApp } from '@/store/app'
import { useAsync } from '@/hooks/useAsync'
import { MembersSummary, PlanCard, QuoteButton, QuoteInputs, planTagline } from '@/components/insurance'
import { Alert, Card, Empty, PageHead, Skeleton, Spinner, useToast } from '@/components/ui'
import { cx, inr, lakh, num } from '@/utils/format'

// ================= Explore =================
export function ExplorePlans() {
  const input = useApp((s) => s.quoteInput)
  const compare = useApp((s) => s.compare)
  const [showInputs, setShowInputs] = useState(false)
  const [sort, setSort] = useState<PlanSort>('premium')
  const [noCopay, setNoCopay] = useState(false)
  const [maternity, setMaternity] = useState(false)
  const [maxWait, setMaxWait] = useState<number | null>(null)
  const [availableOnly, setAvailableOnly] = useState(false)
  const [q, setQ] = useState('')

  const { data, loading, error } = useAsync(
    () => listPlans(input, { sort, noCopay, maternity, maxWaitingMonths: maxWait }),
    [JSON.stringify(input), sort, noCopay, maternity, maxWait],
  )
  const list = (data?.plans ?? []).filter((p) =>
    (!availableOnly || p.available) && (!q || (p.name + p.insurer + p.code).toLowerCase().includes(q.toLowerCase())))
  const reset = () => { setNoCopay(false); setMaternity(false); setMaxWait(null); setAvailableOnly(false); setQ('') }

  return (
    <div className="pb-24">
      <PageHead title="Explore plans" sub={<><MembersSummary input={input} />{data?.city ? <span className="text-sm text-muted"> · {data.city}</span> : null}</>} actions={
        <>
          <button className="btn btn-light btn-sm" onClick={() => setShowInputs((s) => !s)}><SlidersHorizontal size={16} /> Edit quote details</button>
          <select className="input h-10 w-auto rounded-full text-sm font-semibold" value={sort} onChange={(e) => setSort(e.target.value as PlanSort)} aria-label="Sort plans">
            <option value="premium">Premium: low to high</option>
            <option value="waiting">Shortest waiting period</option>
            <option value="claims">Best claim settlement</option>
            <option value="hospitals">Largest hospital network</option>
          </select>
        </>
      } />
      {showInputs && (
        <Card className="mb-4" title="Who's covered" action={<button className="icon-btn h-9 w-9" onClick={() => setShowInputs(false)} aria-label="Close"><X size={16} /></button>}>
          <QuoteInputs value={input} onChange={store.setQuoteInput} dense />
          <p className="hint mt-3">Premiums are recalculated by the rating engine on the server.</p>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <aside className="card h-fit lg:sticky lg:top-24">
          <div className="card-head"><h3 className="card-title">Filters</h3><button className="text-[13px] font-semibold text-muted hover:text-ink" onClick={reset}>Reset</button></div>
          <div className="grid gap-5">
            <input className="input h-11" placeholder="Search plans" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search plans" />
            <label className="field">
              <span className="label">Max pre-existing disease wait</span>
              <select className="input" value={maxWait ?? ''} onChange={(e) => setMaxWait(e.target.value ? +e.target.value : null)}>
                <option value="">Any</option>
                {[12, 24, 36].map((m) => <option key={m} value={m}>{m} months or less</option>)}
              </select>
            </label>
            {([
              ['No co-payment', noCopay, setNoCopay],
              ['Maternity cover', maternity, setMaternity],
              ['Available for my family', availableOnly, setAvailableOnly],
            ] as const).map(([l, v, s]) => (
              <label key={l} className="flex items-center gap-2.5 text-sm font-medium">
                <input type="checkbox" className="h-4 w-4 accent-ink" checked={v} onChange={(e) => s(e.target.checked)} /> {l}
              </label>
            ))}
          </div>
        </aside>
        <div>
          {error && <Alert tone="error" className="mb-4">{error}</Alert>}
          {loading && !data ? (
            <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[420px]" />)}</div>
          ) : list.length ? (
            <>
              <div className="grid gap-4 md:grid-cols-2">{list.map((p) => <PlanCard key={p.id} plan={p} input={input} />)}</div>
              {data?.note && <p className="hint mt-3">{data.note}.</p>}
            </>
          ) : !error ? (
            <Card><Empty title="No plans match these filters" text="Try clearing a filter." action={<button className="btn btn-dark btn-sm" onClick={reset}>Clear filters</button>} /></Card>
          ) : null}
        </div>
      </div>
      {compare.length > 0 && <CompareTray ids={compare} names={Object.fromEntries((data?.plans ?? []).map((p) => [p.id, p.name]))} />}
    </div>
  )
}

function CompareTray({ ids, names }: { ids: string[]; names: Record<string, string> }) {
  return (
    <div className="fixed bottom-4 left-1/2 z-30 flex w-[min(720px,calc(100%-24px))] -translate-x-1/2 animate-rise items-center gap-3 rounded-full bg-ink py-2 pl-5 pr-2 text-white shadow-lg">
      <GitCompare size={18} className="flex-none text-lime" />
      <div className="flex min-w-0 flex-1 gap-1.5 overflow-x-auto [scrollbar-width:none]">
        {ids.map((id) => (
          <span key={id} className="chip flex-none bg-dark-2 text-white">{names[id] ?? id}<button onClick={() => store.toggleCompare(id)} aria-label="Remove"><X size={12} /></button></span>
        ))}
        <span className="flex-none self-center text-xs text-[#8b8b94]">{ids.length}/3</span>
      </div>
      <Link to="/compare" className={cx('btn btn-lime btn-sm', ids.length < 2 && 'pointer-events-none opacity-50')}>Compare</Link>
    </div>
  )
}

// ================= Plan details =================
export function PlanDetails() {
  const { id = '' } = useParams()
  const input = useApp((s) => s.quoteInput)
  const compare = useApp((s) => s.compare)
  const toast = useToast()
  const members = membersOf(input)
  // One priced row per cover option, from the server.
  const { data, loading, error } = useAsync(
    () => Promise.all(COVERS.map((c) => comparePlans([id], members, c).then((r) => ({ cover: c, plan: r.plans[0] })))),
    [id, JSON.stringify(members)],
  )
  if (loading && !data) return <Spinner label="Loading plan…" />
  if (error || !data) return <Card><Empty title="Plan not found" text={error || 'This plan may have been withdrawn.'} action={<Link to="/plans" className="btn btn-dark btn-sm">Back to plans</Link>} /></Card>

  const plan = data[0].plan
  const f = plan.features
  const current = data.find((d) => d.cover === input.cover)?.plan
  const ok = current?.annualPremium != null

  return (
    <div>
      <Link to="/plans" className="link mb-3 text-muted"><ArrowLeft size={16} /> All plans</Link>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="grid min-w-0 content-start gap-4">
          <section className="card">
            <div className="mb-2 flex flex-wrap gap-1.5"><span className="chip">{plan.code}</span>{plan.popular && <span className="chip chip-lime">Popular</span>}<span className="chip"><Star size={12} className="fill-star text-star" /> {f.claimSettlementRatio}% claims settled</span></div>
            <h1 className="page-title">{plan.name}</h1>
            <p className="mt-1 text-muted">{plan.insurer} · {planTagline(plan)}</p>
            <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-4">
              {[
                ['Room rent', f.roomRent],
                ['Co-payment', f.copayPct ? `${f.copayPct}% per claim` : 'None'],
                ['Restoration', f.restoration],
                ['Maternity', f.maternity],
                ['PED waiting', `${f.waitingPeriodMonths} months`],
                ['Cashless hospitals', num(f.cashlessHospitals)],
                ['Claim settlement', `${f.claimSettlementRatio}%`],
                ['Covers offered', data.filter((d) => d.plan.unavailableReason !== 'Not offered at this cover amount').map((d) => lakh(d.cover)).join(' · ')],
              ].map(([k, v]) => (
                <div key={k} className="rounded-2xl bg-surface-2 p-3.5"><div className="text-[12.5px] text-muted">{k}</div><div className="mt-0.5 text-sm font-semibold">{v}</div></div>
              ))}
            </div>
          </section>
          <Card title="Waiting periods">
            <div className="grid gap-3 sm:grid-cols-3">
              {[
                ['Initial waiting', '30 days', 'Illness only; accidents are covered from day one'],
                ['Pre-existing diseases', `${f.waitingPeriodMonths} months`, 'For conditions declared at proposal'],
                ['Maternity', f.hasMaternity ? f.maternity : 'Not covered', f.hasMaternity ? 'Per the policy wording' : 'Choose a plan with maternity cover'],
              ].map(([k, v, d]) => <div key={k} className="rounded-2xl bg-surface-2 p-4"><div className="text-[13px] text-muted">{k}</div><div className="mt-1 text-lg font-semibold">{v}</div><div className="mt-1 text-[12.5px] text-muted">{d}</div></div>)}
            </div>
            <Link to={`/ask?plan=${plan.id}`} className="link mt-4"><MessageSquareText size={15} /> Ask a question about this plan's wording →</Link>
          </Card>
        </div>

        <aside className="card h-fit xl:sticky xl:top-24">
          <div className="card-head"><h3 className="card-title">Your premium</h3><span className="chip">{lakh(input.cover)}</span></div>
          <MembersSummary input={input} />
          {ok ? (
            <>
              <strong className="mt-3 block text-[38px] font-medium leading-tight tracking-[-0.04em]">{inr(current!.annualPremium!)}</strong>
              <span className="text-sm text-muted">per year, before 5% online discount & add-ons</span>
            </>
          ) : <p className="mt-3 font-semibold text-[#c0262d]">Not available: {current?.unavailableReason}</p>}
          <div className="mt-4 grid gap-2">
            {data.map(({ cover, plan: p }) => (
              <button key={cover} disabled={p.annualPremium == null} onClick={() => store.setQuoteInput({ ...input, cover })} className={cx('flex items-center justify-between rounded-2xl border px-4 py-3 text-sm font-semibold transition disabled:opacity-50', cover === input.cover ? 'border-ink bg-ink text-white' : 'border-line hover:border-[#c9c9d1]')}>
                <span>{lakh(cover)} cover</span><span>{p.annualPremium != null ? inr(p.annualPremium) : 'Not offered'}</span>
              </button>
            ))}
          </div>
          <div className="mt-4 grid gap-2">
            <QuoteButton plan={plan} input={input} disabled={!ok} className="btn btn-dark" label="Continue to premium breakdown" />
            <button className="btn btn-light" onClick={() => { if (!store.toggleCompare(plan.id)) toast('You can compare up to 3 plans', 'error') }}>
              {compare.includes(plan.id) ? <><Minus size={16} /> Remove from compare</> : <><Plus size={16} /> Add to compare</>}
            </button>
          </div>
        </aside>
      </div>
    </div>
  )
}

// ================= Compare =================
export function ComparePlans() {
  const ids = useApp((s) => s.compare)
  const input = useApp((s) => s.quoteInput)
  const navigate = useNavigate()
  const [diffOnly, setDiffOnly] = useState(false)
  const members = membersOf(input)
  const all = useAsync(() => listPlans(input), [JSON.stringify(input)])
  const cmp = useAsync(() => (ids.length ? comparePlans(ids, members, input.cover) : Promise.resolve({ plans: [] as Plan[] })), [ids.join(','), JSON.stringify(input)])
  const selected = cmp.data?.plans ?? []
  const available = (all.data?.plans ?? []).filter((p) => !ids.includes(p.id))

  const rows: [string, (p: Plan) => string, 'low' | 'high' | null][] = [
    ['Annual premium', (p) => (p.annualPremium != null ? inr(p.annualPremium) : `Not available — ${p.unavailableReason}`), 'low'],
    ['Insurer', (p) => p.insurer, null],
    ['Co-payment', (p) => (p.features.copayPct ? `${p.features.copayPct}%` : 'None'), 'low'],
    ['Room rent', (p) => p.features.roomRent, null],
    ['Restoration', (p) => p.features.restoration, null],
    ['Pre-existing disease wait', (p) => `${p.features.waitingPeriodMonths} months`, 'low'],
    ['Maternity', (p) => p.features.maternity, null],
    ['Cashless hospitals', (p) => num(p.features.cashlessHospitals), 'high'],
    ['Claim settlement ratio', (p) => `${p.features.claimSettlementRatio}%`, 'high'],
  ]
  const numeric = (s: string) => (s === 'None' ? 0 : parseFloat(s.replace(/[^\d.]/g, '')))
  const best = (vals: string[], dir: 'low' | 'high' | null) => {
    if (!dir || vals.length < 2) return -1
    const n = vals.map(numeric)
    if (n.some(isNaN) || new Set(n).size === 1) return -1
    return n.indexOf(dir === 'low' ? Math.min(...n) : Math.max(...n))
  }

  return (
    <div>
      <PageHead title="Compare plans" sub={<MembersSummary input={input} />} actions={
        <>
          <label className="flex items-center gap-2 text-sm font-semibold"><input type="checkbox" className="h-4 w-4 accent-ink" checked={diffOnly} onChange={(e) => setDiffOnly(e.target.checked)} /> Show differences only</label>
          {ids.length > 0 && <button className="btn btn-light btn-sm" onClick={() => store.setCompare([])}>Clear</button>}
        </>
      } />
      {ids.length < 3 && available.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-muted">Add a plan:</span>
          {available.map((p) => <button key={p.id} className="btn btn-light btn-xs" onClick={() => store.toggleCompare(p.id)}><Plus size={14} /> {p.name}</button>)}
        </div>
      )}
      {cmp.error && <Alert tone="error" className="mb-4">{cmp.error}</Alert>}
      {ids.length < 2 ? (
        <Card><Empty icon={GitCompare} title="Pick at least 2 plans to compare" text="Add up to three plans using the buttons above or from Explore plans." action={<Link to="/plans" className="btn btn-dark btn-sm">Explore plans</Link>} /></Card>
      ) : cmp.loading && !selected.length ? <Spinner /> : (
        <Card>
          <div className="table-wrap">
            <table className="tbl min-w-[640px] table-fixed">
              <thead>
                <tr>
                  <th className="w-[200px]">Feature</th>
                  {selected.map((p) => (
                    <th key={p.id}>
                      <div className="flex items-center justify-between gap-2 py-1">
                        <span className="text-[15px] font-semibold text-ink">{p.name}</span>
                        <button className="icon-btn h-7 w-7" onClick={() => store.toggleCompare(p.id)} aria-label={`Remove ${p.name}`}><X size={13} /></button>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(([label, fn, dir]) => {
                  const vals = selected.map(fn)
                  const same = new Set(vals).size === 1
                  if (diffOnly && same) return null
                  const b = best(vals, dir)
                  return (
                    <tr key={label}>
                      <td className="font-semibold text-muted">{label}</td>
                      {vals.map((v, i) => (
                        <td key={i} className={cx('whitespace-normal', !same && 'font-semibold')}>
                          <span className={cx(i === b && 'rounded-lg bg-lime px-2 py-0.5')}>{v}</span>
                        </td>
                      ))}
                    </tr>
                  )
                })}
                <tr>
                  <td />
                  {selected.map((p) => (
                    <td key={p.id} className="whitespace-normal">
                      <div className="grid gap-2">
                        <QuoteButton plan={p} input={input} disabled={p.annualPremium == null} />
                        <button className="btn btn-light btn-sm" onClick={() => navigate(`/plans/${p.id}`)}>Details</button>
                      </div>
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
          <p className="hint mt-3"><Check size={12} className="inline" /> Highlighted cells mark the best value in that row. Premiums are before the 5% online discount and add-ons.</p>
        </Card>
      )}
    </div>
  )
}
