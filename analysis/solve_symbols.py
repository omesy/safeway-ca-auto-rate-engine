"""Back-solve the comp/coll symbol each vehicle must have had on the website,
using only anchor lines. Every other factor comes from the filing."""
import itertools, json, sys
from decimal import Decimal
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.rating import *  # noqa

def m(s): return Decimal(s.replace('$','').replace(',',''))

def solve(risk, point):
    tr=Trace(); T=Tables(resolve_rate_set(date.fromisoformat(risk['Effective'][:10]))['data_dir'])
    vehs=risk['Auto']['Vehicles']; drivers=[classify_driver(d,tr) for d in risk['Auto']['Drivers']]
    sels=selections_by_vehicle(point['selections'],len(vehs),tr)
    cps=sorted({r[3] for r in T.f['symbol_2011_newer']['rows']}); cls=sorted({r[4] for r in T.f['symbol_2011_newer']['rows']})
    pairs={(a,b):None for a in cps for b in cls}
    sols=[]
    for perm in itertools.permutations(range(len(drivers)),len(vehs)):
        per=[]
        for i,v in enumerate(vehs):
            sfx='' if i==0 else f' (vehicle {i+1})'
            want=(m(point['lines']['Comprehensive Coverage'+sfx]),m(point['lines']['Collision Coverage'+sfx]))
            hits=[]
            for (cp,cl),syms in pairs.items():
                out=rate_vehicle(T,v,i,len(vehs),sels[i],drivers[perm[i]],Trace(),False,{'COMP':cp,'COLL':cl})
                if (out['COMP'],out['COLL'])==want: hits.append((cp,cl))
            per.append(hits)
        if all(per): sols.append(({f'veh{i+1}':drivers[d].name.split(' (')[1][:-1] for i,d in enumerate(perm)},per))
    return sols

if __name__=="__main__":
  for wd in sorted(Path(sys.argv[1]).glob('walk_*')):
    w=json.loads((wd/'walk.json').read_text()); print(wd.name,[f"{v['Year']} {v['Model']}" for v in w['risk']['Auto']['Vehicles']])
    [print('   ',a,p) for a,p in solve(w['risk'],w['sweep']['anchor'])]
