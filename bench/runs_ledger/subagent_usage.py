"""Sum token usage and wall duration per Claude Code subagent from its transcript (agent-*.jsonl + .meta.json).
Usage: python bench/runs_ledger/subagent_usage.py <session>/subagents <out.json>
Counts each API message id once; copies no transcript text, only descriptions, models, token counts and times."""
import json,glob,sys,os,datetime,collections
d=sys.argv[1]; out=sys.argv[2]
rows=[]
for mf in sorted(glob.glob(os.path.join(d,'*.meta.json'))):
    m=json.load(open(mf,encoding='utf-8'))
    jf=mf.replace('.meta.json','.jsonl')
    if not os.path.exists(jf): continue
    seen={}; ts=[]
    for l in open(jf,encoding='utf-8',errors='replace'):
        try: j=json.loads(l)
        except: continue
        if j.get('timestamp'): ts.append(j['timestamp'])
        msg=j.get('message')
        if j.get('type')=='assistant' and isinstance(msg,dict) and msg.get('usage'):
            seen[msg.get('id') or j.get('uuid')]=(msg['usage'], msg.get('model'))
    u=collections.Counter()
    models=collections.Counter()
    for us,mod in seen.values():
        for k in ('input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens'):
            u[k]+=us.get(k) or 0
        models[mod]+=1
    t=[datetime.datetime.fromisoformat(x.replace('Z','+00:00')) for x in ts]
    rows.append(dict(agent=os.path.basename(jf), desc=m.get('description'), model=m.get('pickedEffortModel') or m.get('model'),
        effort=m.get('effort'), finished=m.get('finished'), api_calls=len(seen), msg_models=dict(models), **u,
        start=min(t).isoformat() if t else None, end=max(t).isoformat() if t else None,
        dur_s=(max(t)-min(t)).total_seconds() if t else None))
json.dump(rows,open(out,'w',encoding='utf-8'),indent=1)
c=collections.Counter()
for r in rows:
    k=r['desc'] or ''
    c[' '.join(k.split()[:2])]+=1
for k,v in c.most_common(): print(v,k)
