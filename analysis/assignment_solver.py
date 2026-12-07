import sys,json,itertools
sys.path.insert(0,'/home/claude/rate_engine')
from engine.rating import *
from compare_walks import money
from pathlib import Path
from decimal import Decimal
rows=[]
for wd in sorted(Path('/home/claude/data/safeway-ca-auto-task/walks').glob('walk_*')):
    w=json.loads((wd/'walk.json').read_text()); risk=w['risk']
    nd=len(risk['Auto']['Drivers']); nv=len(risk['Auto']['Vehicles'])
    pts=[('anchor',None,None,w['sweep']['anchor'])]+[('pt',p['axis'],p['target'],p) for p in w['sweep']['points'] if not p.get('skipped')]
    for kind,axis,target,p in pts:
        sel=dict(p['selections'])
        if axis: sel[axis]=target
        good=[]
        for perm in itertools.permutations(range(nd),nv):
            q=quote(risk,sel,assignment_override=perm)
            if all(Decimal(q['lines'].get(k,'0'))==money(v) for k,v in p['lines'].items() if k not in('Total Premium','Total Fees')):
                good.append(perm)
        best=quote(risk,sel)
        rows.append({'walk':wd.name,'axis':axis,'target':target,'site_perms':good,'engine':best['driver_assignment']})
json.dump(rows,open('/home/claude/rate_engine/assign_solutions.json','w'))
import collections
c=collections.Counter((r['walk'],len(r['site_perms'])>0) for r in rows)
print(sorted(c.items()))
