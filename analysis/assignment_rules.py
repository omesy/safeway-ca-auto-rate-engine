import sys,json,itertools
sys.path.insert(0,'/home/claude/rate_engine')
from engine.rating import *
from pathlib import Path
from decimal import Decimal
sol=json.load(open('/home/claude/rate_engine/assign_solutions.json'))
walks={wd.name:json.loads((wd/'walk.json').read_text()) for wd in Path('/home/claude/data/safeway-ca-auto-task/walks').glob('walk_*')}
T=Tables('PERR-134856483')
def ctx(r):
    w=walks[r['walk']]; risk=w['risk']
    p=w['sweep']['anchor'] if r['axis'] is None else next(x for x in w['sweep']['points'] if x['axis']==r['axis'] and x['target']==r['target'])
    sel=dict(p['selections']);
    if r['axis']: sel[r['axis']]=r['target']
    tr=Trace(); vehs=risk['Auto']['Vehicles']; drv=[classify_driver(d,tr) for d in risk['Auto']['Drivers']]
    sels=selections_by_vehicle(sel,len(vehs),tr); syms=[resolve_symbols(v,'x',tr)[0] for v in vehs]
    for s in sels:
        if s['COLL'] and not s['COMP']: s['COLL']=None; s['RENTAL']=None
    return vehs,drv,sels,syms
def prem(vehs,sels,syms,i,d,nv):
    return sum(rate_vehicle(T,vehs[i],i,nv,sels[i],d,Trace(),False,symbol_override=syms[i]).values())
def rule(name,vehs,drv,sels,syms):
    nv=len(vehs); nd=len(drv)
    if name=='max_total':
        return max(itertools.permutations(range(nd),nv),key=lambda p:sum(prem(vehs,sels,syms,i,drv[d],nv) for i,d in enumerate(p)))
    # driver rank: premium of driver averaged over vehicles; vehicle rank: premium with each driver averaged
    M=[[prem(vehs,sels,syms,i,drv[d],nv) for d in range(nd)] for i in range(nv)]
    if name.startswith('rank'):
        vkey={'rank_vpremium':lambda i:sum(M[i]), 'rank_order':lambda i:-i}[name]
        vord=sorted(range(nv),key=vkey,reverse=True)
        dord=sorted(range(nd),key=lambda d:sum(M[i][d] for i in range(nv)),reverse=True)
        p=[None]*nv
        for k,i in enumerate(vord): p[i]=dord[k]
        return tuple(p)
    if name=='greedy':  # highest single cell first
        p=[None]*nv; usedd=set(); usedv=set()
        cells=sorted(((M[i][d],i,d) for i in range(nv) for d in range(nd)),reverse=True)
        for val,i,d in cells:
            if i in usedv or d in usedd: continue
            p[i]=d; usedv.add(i); usedd.add(d)
        return tuple(p)
names=['max_total','rank_vpremium','rank_order','greedy']
score={n:[0,0] for n in names}; fails={n:[] for n in names}
for r in sol:
    if not r['site_perms']: continue
    c=ctx(r); good={tuple(p) for p in r['site_perms']}
    for n in names:
        ok=rule(n,*c) in good; score[n][0]+=ok; score[n][1]+=1
        if not ok: fails[n].append((r['walk'],r['axis'],r['target']))
for n in names: print(n,score[n], fails[n][:6])

def prem_noexp(vehs,sels,syms,i,d,nv):
    o=rate_vehicle(T,vehs[i],i,nv,sels[i],d,Trace(),False,symbol_override=syms[i])
    gdk='gd' if d.good_driver else 'ngd'
    e=Decimal(T.f['expense_additive'][gdk]['first' if i==0 else 'additional']) if sels[i].get('BIPD') else 0
    return {'noexp':sum(o.values())-e-o['RENTAL'], 'noexp_withrental':sum(o.values())-e, 'bipd_only':o['BIPD']-e}
for variant in ['noexp','noexp_withrental','bipd_only']:
    ok=0;tot=0;bad=[]
    for r in sol:
        if not r['site_perms']: continue
        vehs,drv,sels,syms=ctx(r); nv=len(vehs); nd=len(drv)
        M=[[prem_noexp(vehs,sels,syms,i,drv[d],nv)[variant] for d in range(nd)] for i in range(nv)]
        p=[None]*nv; ud=set(); uv=set()
        for val,i,d in sorted(((M[i][d],-i,d) for i in range(nv) for d in range(nd)),reverse=True):
            i=-i
            if i in uv or d in ud: continue
            p[i]=d; uv.add(i); ud.add(d)
        g=tuple(p) in {tuple(x) for x in r['site_perms']}; ok+=g; tot+=1
        if not g: bad.append((r['walk'],r['axis'],r['target'][:12] if r['target'] else None))
    print(variant,ok,tot,bad[:10])
