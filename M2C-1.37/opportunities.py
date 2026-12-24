"""Historical feasibility only. At most one target per trace in each hypothetical setting."""
from analyze import rows,save,group,check,decorate,v,side,median,SCENES,defaultdict

def pool(r):
    return {1371:'A70',1372:'B70',1373:'C'+str(r['load'])}[r['stage']]

def ident(r):
    return (r['host'],r['scene'],r['seed'])

def accepts(r,scope,rule,lag):
    n=r['n']
    yes={'2':n==2,'3':n==3,'4-6':4<=n<=6,'7+':n>=7,'4+':n>=4,'2+':n>=2}[scope]
    if not yes:return False
    k='p'+(str(lag) if lag else '')
    if r[k+'0']==r[k+'1']:return False
    s=side(r,k)
    age=v(r,'age',s)<v(r,'age',1-s)
    work=v(r,'w',s)>v(r,'w',1-s)+1e-6
    return {'age':age,'W':work,'both':age and work,'any':True}[rule]

def main():
    trials=defaultdict(list)
    for r in rows('trials.csv'):
        if r['policy']=='shortest':trials[pool(r)].append(r)
    hist=defaultdict(list)
    for r in rows('ties137.csv.gz'):
        if r['policy']=='shortest' and r['h0']==r['h1'] and r['n']>=2:
            hist[ident(r)].append(r)
    check(len({ident(r) for ts in trials.values() for r in ts})==sum(map(len,trials.values())),'duplicate trace')
    out=[]
    for phase,ts in sorted(trials.items()):
        for scope in ('2','3','4-6','7+','4+','2+'):
            for rule in ('age','W','both','any'):
                for lag in (0,10,50) if scope in ('4-6','4+') and rule in ('age','both') else (0,):
                    hits={ident(t):[r for r in hist[ident(t)] if accepts(r,scope,rule,lag)] for t in ts}
                    for host,scene,uu in [('AB','all',ts)]+[(h,'all',[t for t in ts if t['host']==h]) for h in 'AB']+[
                         ('AB',sc,[t for t in ts if t['scene']==sc]) for sc in SCENES]:
                        matches=[hits[ident(t)] for t in uu]
                        first=[v[0] for v in matches if v]
                        first_seconds=[r['sec']-30 for r in first]
                        out.append(dict(phase=phase,depth=scope,oppose=rule,lag_ms=lag,host=host,scene=scene,
                            trials=len(uu),opportunities=sum(map(len,matches)),by30=sum(t<30 for t in first_seconds),
                            by60=sum(t<60 for t in first_seconds),by90=len(first),
                            median_s_triggered=median(first_seconds) if first else None,
                            P_low_selected=sum(r['side']==side(r,'p'+str(lag) if lag else 'p') for r in first),
                            W_strict_against=sum(accepts(r,scope,'W',lag) for r in first),
                            W_unresolved=sum(abs(r['w0']-r['w1'])<=1e-6 for r in first),
                            P_low_first_old_ends=sum(side(r,'next')==side(r,'p'+str(lag) if lag else 'p')
                                                  and r['next0']!=r['next1'] for r in first),
                            P0_selected_lower=sum(r['side']==side(r,'p') for r in first if r['p0']!=r['p1']),
                            same_first_zero=sum(bool(a) and a[0] is next((r for r in hist[ident(t)]
                                if accepts(r,scope,rule,0)),None) for a,t in zip(matches,uu))))
    save('opportunities.csv',out)
    for r in out:
        if r['host']=='AB' and r['scene']=='all' and r['lag_ms']==0 and r['oppose']=='age':
            print(r['phase'],r['depth'],r['opportunities'],r['by30'],r['by60'],r['by90'],r['trials'])
if __name__=='__main__':main()
