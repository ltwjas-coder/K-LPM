"""One row per observed state. Project all policies onto the original trajectory."""
from collections import defaultdict, Counter
from statistics import fmean,median
from random import Random
import csv, gzip, math
from extract137 import HOME,save,check,POLICIES,SCENES

def rows(file,fields=()):
    with (gzip.open(HOME/file,'rt',encoding='utf8',newline='') if file.endswith('.gz') else
          (HOME/file).open(encoding='utf-8-sig',newline='')) as fp:
        for row in csv.DictReader(fp):
            yield {k:(v if k in ('host','scene','policy') else float(v) if '.' in v or 'e' in v else int(v))
                   for k,v in row.items() if not fields or k in fields}

def v(x,key,j):
    return x[key+str(j)]

def side(x,key):
    a,b=x[key+'0'],x[key+'1']
    return x['parity'] if a==b else int(b<a)

def decorate(x):
    j=x['side']; u=1-j
    x['stage_id']={1371:'A70',1372:'B70',1373:'C'+str(x['load'])}[x['stage']]
    x['same']=x['h0']==x['h1']
    x['eqp']=x['p0']==x['p1']
    x['p']=side(x,'p')
    x['low']=min(x['p0'],x['p1'])
    x['high']=max(x['p0'],x['p1'])
    x['toward']=x['p']==j
    x['old_side']=int(x['age1']>x['age0'])
    x['stratum']=str(x['n']) if x['n']<4 else '4+'
    x['signal']='same' if x['same'] else 'agree' if v(x,'h',x['p'])>v(x,'h',1-x['p']) else 'conflict'
    x['measured_hit']=v(x,'h',j)==x['hit']
    return x

def group(data,keys):
    bins=defaultdict(list)
    for r in data:bins[tuple(r[k] for k in keys)].append(r)
    return sorted(bins.items())

def share(seq):
    a=list(seq)
    return fmean(a) if a else None

def summary(xs):
    dif=[r for r in xs if not r['eqp']]
    same=[r for r in dif if r['same']]
    cf=[r for r in dif if r['signal']=='conflict']
    return dict(ties=len(xs),pdiff=len(dif),same=len(same),conflict=len(cf),
                progress=sum(r['p']!=r['parity'] for r in same),
                veto=sum(r['p']==r['parity'] for r in cf))

def pos(x,rule):
    if rule=='older':return x['old_side']
    if rule=='W':return x['wside']
    if rule=='S':return x['parity']
    if rule=='P':return x['p']
    if rule=='oldest':return int(x['old1']>x['old0'])
    if rule=='latest':return int(x['young1']>x['young0'])
    return side(x,rule)

def opp(r):
    return abs(r['w0']-r['w1'])>1e-6 and r['wside']!=r['p']

def race(data):
    # Outcomes of both pre-existing cohorts observed after original routing. Exclude exact outcome ties.
    scores={}
    for lab in ('next','mean','clear','pub'):
        a=[r for r in data if r[lab+'0']!=r[lab+'1']]
        scores[lab+'_n']=len(a)
        for name in ('P','S','W','older','oldest','latest'):
            scores[lab+'_'+name]=sum(pos(r,name)==side(r,lab) for r in a)
        scores[lab+'_P_adv_ms']=share(v(r,lab,1-r['p'])-v(r,lab,r['p']) for r in a)
    return dict(states=len(data),to_low=sum(x['toward'] for x in data),
        P_W_same=sum(x['p']==x['wside'] for x in data),P_age_same=sum(x['p']==x['old_side'] for x in data),
        W_strict_opp=sum(opp(r) for r in data),
        before_last=sum(v(x,'overlap',x['side']) for x in data),
        hit_exact=sum(x['measured_hit'] for x in data),**scores)

def exposure(trials):
    out=[]
    for t in trials:t['phase']={1371:'A70',1372:'B70',1373:'C'+str(t['load'])}[t['stage']]
    for (phase,policy),ts in group(trials,('phase','policy')):
        for host,scene,yy in [('AB','all',ts)]+[(h,'all',[r for r in ts if r['host']==h]) for h in 'AB']+[
                ('AB',sc,[r for r in ts if r['scene']==sc]) for sc in SCENES]:
            out.append(dict(phase=phase,policy=policy,host=host,scene=scene,trials=len(yy),
                       **{f:sum(r[f] for r in yy) for f in list(ts[0])[7:-1]}))
    return out

def block_sums(pairs):
    return (sum(t['w']*t['diff_ms'] for t in pairs),sum(t['w'] for t in pairs))

def interval(blocks):
    """Exploratory percentile interval. Resample entire repeats within each fixed machine."""
    rng=Random(1372406)
    arrays=[[blocks.get((h,i),(0.,0.)) for i in range(20)] for h in 'AB']
    vals=[]
    for _ in range(16000):
        sample=rng.choices(arrays[0],k=20)+rng.choices(arrays[1],k=20)
        den=sum(z[1] for z in sample)
        if den:vals.append(sum(z[0] for z in sample)/den)
    vals.sort()
    return (vals[399],vals[15599]) if len(vals)==16000 else (None,None)

def match(data,mode,scope='trial',ci=False):
    # Match unordered P pair and unordered forecast hits. Exposure is the chosen side's P rank.
    # Overlap weights n_low*n_high/(n_low+n_high), only bins with both actions observed.
    fields=['host','scene','n','low','high','size','minh','maxh']
    if not scope.startswith('across'):fields+=['rep']
    if scope=='side':fields+=['side']
    if scope=='work':fields+=['work_bin']
    if scope=='age':fields+=['age_bin']
    if scope in ('joint','across_joint'):fields+=['age_bin','work_bin']
    t=[]
    for key,xs in group(data,tuple(fields)):
        lo=[x for x in xs if x['toward']]
        hi=[x for x in xs if not x['toward']]
        if not lo or not hi:continue
        def avg(a,k):return fmean(x[k] for x in a)
        t.append(dict(zip(fields,key),nl=len(lo),nh=len(hi),w=len(lo)*len(hi)/len(xs),
            low_ms=avg(lo,'ttft'),high_ms=avg(hi,'ttft'),diff_ms=avg(hi,'ttft')-avg(lo,'ttft'),
            actual_hit_delta=avg(hi,'hit')-avg(lo,'hit'),lag_delta=avg(hi,'lag')-avg(lo,'lag'),
            age_delta=avg(hi,'sel_age')-avg(lo,'sel_age'),work_delta=avg(hi,'sel_work')-avg(lo,'sel_work')))
    def weighted(k):return (sum(a['w']*a[k] for a in t)/sum(a['w'] for a in t)) if t else None
    bl={} if scope.startswith('across') else {k:block_sums(x) for k,x in group(t,('host','rep'))}
    lower,upper=interval(bl) if ci and len(bl)>=30 else (None,None)
    stats=dict(contrast=mode,scope=scope,eligible=len(data),matched=sum(a['nh']+a['nl'] for a in t),
        nlow=sum(a['nl'] for a in t),nhigh=sum(a['nh'] for a in t),cells=len(t),
        clusters=len(bl) if bl else None,positive=sum(x[0]>0 for x in bl.values()) if bl else None,
        low_ms=weighted('low_ms'),high_ms=weighted('high_ms'),delta_ms=weighted('diff_ms'),
        lo95=lower,hi95=upper,hit_delta=weighted('actual_hit_delta'),lag_delta=weighted('lag_delta'),
        age_delta=weighted('age_delta'),work_delta=weighted('work_delta'))
    return stats,t

def add_features(x):
    x['minh'],x['maxh']=sorted((x['h0'],x['h1']))
    x['sel_work']=v(x,'w',x['side'])
    x['sel_age']=v(x,'age',x['side'])
    x['age_bin']=int(x['sel_age']//100)
    x['work_bin']=int(x['sel_work']//10)
    return x

def delay(xs,ms):
    key='p'+(str(ms) if ms else '')
    same=[r for r in xs if r['same']]
    a=[r for r in same if v(r,key,0)!=v(r,key,1)]
    ref=[r for r in same if not r['eqp']]
    moves={id(r) for r in a if side(r,key)!=r['parity']}
    base={id(r) for r in ref if r['p']!=r['parity']}
    return dict(lag_ms=ms,same=len(same),signal=len(a),progress=len(moves),kept=len(moves&base),
                lost=len(base-moves),new=len(moves-base),
                next_n=sum(r['next0']!=r['next1'] for r in a),
                next_correct=sum(r['next0']!=r['next1'] and side(r,key)==side(r,'next') for r in a))

def main():
    trials=list(rows('trials.csv'))
    ex=exposure(trials)
    save('exposure.csv',ex)
    groups=defaultdict(list)
    for x in rows('ties137.csv.gz'):
        if x['policy'] not in POLICIES:continue
        decorate(x)
        groups[x['stage_id'],x['policy']].append(x)
    races=[];matches=[];lags=[];depth=[];ppairs=[];blocks=[]
    for (stage,policy),a in sorted(groups.items()):
        meta=dict(phase=stage,policy=policy)
        ref=stage=='B70' and policy=='shortest'
        deep=[r for r in a if r['n']>=2]
        for (n,),sub in group(a,('n',)):
            depth.append(dict(**meta,n=n,**summary(sub)))
        for ms in (0,10,50):lags.append(dict(**meta,**delay(deep,ms)))
        same=[add_features(r) for r in deep if not r['eqp'] and r['same']]
        cf=[add_features(r) for r in deep if not r['eqp'] and r['signal']=='conflict']
        one=[add_features(r) for r in a if not r['eqp'] and r['same'] and r['n']==1]
        slices=[('same',same),('conflict',cf),('one',one)]
        if ref:
            slices+=[('q2',[x for x in same if x['n']==2]),('q3',[x for x in same if x['n']==3]),
                     ('q4plus',[x for x in same if x['n']>=4]),
                     ('gap1',[x for x in same if x['high']-x['low']==1]),
                     ('gap2plus',[x for x in same if x['high']-x['low']>=2]),
                     ('W_opposes',[x for x in same if opp(x)]),
                     ('age_opposes',[x for x in same if x['old_side']!=x['p']]),
                     ('both_oppose',[x for x in same if x['old_side']!=x['p'] and opp(x)]),
                     ('age_W_agree_P',[x for x in same if x['old_side']==x['p']==x['wside']]),
                     ('accurate_selected',[x for x in same if x['measured_hit']]),
                     ('p0_1',[x for x in same if x['low']==0 and x['high']==1])]
            for name in ('host','scene'):
                slices.extend((key[0],xs) for key,xs in group(same,(name,)))
            for key,sub in group(same,('n','low','high')):
                ppairs.append(dict(n=key[0],low=key[1],high=key[2],**race(sub)))
            for key,sub in group(same,('host','rep')):
                blocks.append(dict(host=key[0],rep=key[1],**race(sub)))
        for mode,xs in slices:
            races.append(dict(**meta,subset=mode,**race(xs)))
            if mode=='same':
                for tolow in (True,False):
                    races.append(dict(**meta,subset='routed_low' if tolow else 'routed_high',
                                      **race([x for x in same if x['toward']==tolow])))
            scopes=['trial','across']+(['side','age','work','joint','across_joint'] if ref and mode=='same' else [])
            for scope in scopes:
                ans,cells=match(xs,mode,scope,ci=ref and mode in ('same','q2','q3','q4plus','gap1','gap2plus') and scope=='trial')
                matches.append(dict(**meta,**ans))
                if ref and scope=='trial' and mode=='same':save('matched_cells.csv',cells)
    save('race.csv',races)
    save('matched_ttft.csv',matches)
    save('delays.csv',lags)
    save('depth.csv',depth)
    save('P_pairs.csv',ppairs)
    save('blocks.csv',blocks)
    print('PASS. Depth, exposure, completion races, same-trial contrasts, lag checks saved.')
    for row in matches:
        if row['phase']=='B70' and row['policy']=='shortest' and row['contrast']=='same':print(row)

if __name__=='__main__':main()
