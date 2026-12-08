"""Aggregate scores, timings, tokens and API-equivalent cost for every run -> results/runs_ledger.json (source of
results/RUNS_README.md). Usage: python bench/runs_ledger/aggregate.py <subagent_usage.json> <out.json>
Prices are USD per 1M tokens, API list price (see RUNS_README section 6); CLI runs used plan quota, not $."""
import json, glob, os, re, statistics as st, collections, sys
R = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).replace(os.sep, '/')  # repo root
SUB = sys.argv[1]  # subagents.json
OUT = sys.argv[2]
PRICE = {  # USD per 1M tokens: in, cached-read, cache-write(5m), out
 'opus55': dict(inp=4.0, cr=0.20, cw5=5.0, cw1h=8.0, out=20.0),
 'astra':  dict(inp=8.0, cr=0.40, out=40.0),
 'sol':    dict(inp=2.0, cr=0.10, out=10.0),
 'neon':   dict(inp=3.0, cr=0.15, out=15.0),
}
def q(v):
    v = [x for x in v if x is not None]
    if not v: return None
    v = sorted(v); p90 = v[min(len(v)-1, int(round(0.9*(len(v)-1))))]
    return dict(n=len(v), sum=round(sum(v),1), mean=round(st.mean(v),1), median=round(st.median(v),1), p90=round(p90,1), max=round(max(v),1))
def load(d): return [json.load(open(p, encoding='utf-8')) for p in sorted(glob.glob(d + '/*.json'))]
def correct(r): return bool((r.get('score') or {}).get('correct'))
out = {'vendor_cli': {}, 'claude_batches': {}, 'cc_p2': {}, 'engine_v2': {}, 'cib': [], 'dev_subagents': {}}

# ---- vendor CLI rows (codex / agy) ----
PRICE_OF = {'codex': 'astra', 'codex-gpt-6.2-sol-medium': 'sol', 'agy': 'neon', 'agy-gemini-4-neon-medium': 'neon', 'agy-claude-opus-5-5-medium': 'opus55'}
for tag, pk in PRICE_OF.items():
    for sd in sorted(glob.glob(f'{R}/results/cli_runs/{tag}/*')):
        suite = os.path.basename(sd); rs = load(sd); P = PRICE[pk]
        tot = collections.Counter(); cost = 0.0; per_item_cost = []
        for r in rs:
            u = r.get('usage') or {}
            for k, v in u.items(): tot[k] += v or 0
            if tag.startswith('codex'):
                c = ((u.get('input_tokens',0)-u.get('cached_input_tokens',0))*P['inp'] + u.get('cached_input_tokens',0)*P['cr'] + u.get('output_tokens',0)*P['out'])/1e6
            else:
                c = (u.get('input_tokens',0)*P['inp'] + u.get('cache_read_tokens',0)*P['cr'] + u.get('output_tokens',0)*P['out'])/1e6
            cost += c
            if r.get('status') == 'ok' or u: per_item_cost.append(c)
        att = [r for r in rs if r.get('status') != 'quota_exhausted']
        started = sorted(r['started'] for r in rs if r.get('started'))
        out['vendor_cli'][f'{tag}/{suite}'] = dict(
            label=rs[0].get('label'), price=pk, n_records=len(rs), statuses=dict(collections.Counter(r.get('status') for r in rs)),
            attempted=len(att), correct=sum(correct(r) for r in att),
            feasible=sum(1 for r in att if ((r.get('score') or {}).get('metrics') or {}).get('feasible') == 1.0) if suite == 'p2' else None,
            latency_s=q([r.get('latency_s') for r in att]), tokens=dict(tot), with_usage=sum(1 for r in rs if r.get('usage')),
            cost_usd=round(cost, 4), cost_per_attempted=round(cost/max(1,len(att)), 4), first_start=started[0] if started else None, last_start=started[-1] if started else None)

# ---- Claude subagent transcripts ----
subs = json.load(open(SUB, encoding='utf-8'))
def ccost(r, cw='cw5'):
    P = PRICE['opus55']
    return (r['input_tokens']*P['inp'] + r['cache_read_input_tokens']*P['cr'] + r['cache_creation_input_tokens']*P[cw] + r['output_tokens']*P['out'])/1e6
TOK = ('input_tokens','cache_read_input_tokens','cache_creation_input_tokens','output_tokens')
# batches (P1/P3/C1/C3 Opus row)
batches = {}
for r in subs:
    m = re.match(r'Claude benchmark batch (\S+)', r['desc'] or '')
    if m: batches['batch_' + m.group(1)] = r
bfiles = {os.path.basename(f)[:-5]: json.load(open(f, encoding='utf-8')) for f in glob.glob(f'{R}/results/cli_runs/claude_batches*/*.json')}
suite_alloc = collections.defaultdict(lambda: collections.Counter())
for b, r in sorted(batches.items()):
    items = bfiles[b]; n = len(items); cnt = collections.Counter(x['suite'] for x in items)
    out['claude_batches'][b] = dict(items=n, suites=dict(cnt), api_calls=r['api_calls'], dur_s=round(r['dur_s'],1), **{k: r[k] for k in TOK},
                                   cost_5m=round(ccost(r),4), cost_1h=round(ccost(r,'cw1h'),4), start=r['start'])
    for s, c in cnt.items():  # allocate by item share (estimate)
        for k in TOK: suite_alloc[s][k] += r[k]*c/n
        suite_alloc[s]['cost_5m'] += ccost(r)*c/n; suite_alloc[s]['cost_1h'] += ccost(r,'cw1h')*c/n; suite_alloc[s]['dur_s'] += r['dur_s']*c/n
        suite_alloc[s]['items_sent'] += c
for s in ('cib-c1','cib-c3','p1','p3'):
    rs = load(f'{R}/results/cli_runs/claude/{s}')
    a = suite_alloc[s]
    out['claude_batches']['suite:' + s] = dict(n=len(rs), correct=sum(correct(r) for r in rs), items_sent=a['items_sent'], **{k: round(a[k]) for k in TOK},
                                            cost_5m=round(a['cost_5m'],4), cost_1h=round(a['cost_1h'],4), dur_s_alloc=round(a['dur_s'],1))
# cc P2 row: one subagent per item
cc = {}
for r in subs:
    m = re.match(r'SCHEDBench item (\d+)', r['desc'] or '')
    if m: cc['schedbench-' + m.group(1)] = r
recs = {r['item_id']: r for r in load(f'{R}/results/cli_runs/cc-claude-opus-5-5-medium/p2')}
groups = collections.defaultdict(list)
for iid, rec in recs.items():
    s = cc.get(iid)
    g = 'correct' if correct(rec) else rec['status'] if rec['status'] != 'ok' else 'answered_wrong'
    groups[g].append((iid, s))
    groups['all'].append((iid, s))
for g, L in groups.items():
    S = [s for _, s in L if s]
    out['cc_p2'][g] = dict(n=len(L), with_transcript=len(S), dur_s=q([s['dur_s'] for s in S]),
        **{k: sum(s[k] for s in S) for k in TOK}, out_tok=q([s['output_tokens'] for s in S]), api_calls=sum(s['api_calls'] for s in S),
        cost_5m=round(sum(ccost(s) for s in S),4), cost_1h=round(sum(ccost(s,'cw1h') for s in S),4))
st_ = sorted(s['start'] for s in cc.values()); en_ = sorted(s['end'] for s in cc.values())
out['cc_p2']['window'] = dict(first_start=st_[0], last_end=en_[-1])
out['cc_p2']['scores'] = dict(correct=sum(correct(r) for r in recs.values()), feasible=sum(1 for r in recs.values() if ((r.get('score') or {}).get('metrics') or {}).get('feasible') == 1.0),
    by_family={f: sum(correct(r) for r in recs.values() if f in (r.get('score') or {}).get('detail','')) for f in ('JSPLib','RCPSP-SM')})
# ---- engine SCHEDBench v2 runs ----
for f in sorted(glob.glob(f'{R}/results/schedbench_v2/*/*.jsonl')):
    rows = [json.loads(l) for l in open(f, encoding='utf-8') if l.strip()]
    split = os.path.basename(os.path.dirname(f)); name = os.path.basename(f)
    use = rows[:100] if (split == 'heldout' and name.startswith('e2e')) else rows
    def fam(r): return r.get('source_family')
    out['engine_v2'][f'{split}/{name}'] = dict(lines=len(rows), analysed=len(use),
        joint=sum(1 for r in use if r.get('joint')), feasible=sum(1 for r in use if r.get('feasible')),
        proved_optimal=sum(1 for r in use if r.get('proved_optimal')), below_bks=sum(1 for r in use if r.get('below_bks')),
        by_family={k: dict(n=sum(1 for r in use if fam(r)==k), joint=sum(1 for r in use if fam(r)==k and r.get('joint'))) for k in sorted({fam(r) for r in use})},
        wall_s=q([r.get('wall_s') for r in use]), solver_time_s=q([r.get('time_s') for r in use]),
        mean_gap=round(st.mean([r['gap'] for r in use if r.get('gap') is not None]),4) if any(r.get('gap') is not None for r in use) else None)
# ---- CIB harness (engine + baselines), held-out ----
for r in json.load(open(f'{R}/results/runs/_report_floorfix/summary.json', encoding='utf-8')):
    if r['status'] == 'scored':
        out['cib'].append({k: r.get(k) for k in ('suite','split','model_id','n_items','n_pass','accuracy','wilson_lo','wilson_hi','latency_ms_mean','latency_ms_p50','latency_ms_p90','regret','cost_usd_total','runs')})
# ---- development subagents (this session) ----
dev = [r for r in subs if not re.match(r'(SCHEDBench item|Claude benchmark batch)', r['desc'] or '')]
out['dev_subagents'] = dict(n=len(dev), **{k: sum(r[k] for r in dev) for k in TOK}, api_calls=sum(r['api_calls'] for r in dev),
    dur_s=round(sum(r['dur_s'] or 0 for r in dev)), cost_5m=round(sum(ccost(r) for r in dev),2), cost_1h=round(sum(ccost(r,'cw1h') for r in dev),2),
    models=dict(collections.Counter(m for r in dev for m in r['msg_models'])),
    top=[dict(desc=r['desc'], out=r['output_tokens'], cost_5m=round(ccost(r),2), dur_s=round(r['dur_s'] or 0)) for r in sorted(dev, key=ccost, reverse=True)[:12]])
json.dump(out, open(OUT, 'w', encoding='utf-8'), indent=1)
print('ok')
