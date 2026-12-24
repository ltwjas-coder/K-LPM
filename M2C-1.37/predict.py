"""Predict TTFT only for the selected replica. No counterfactual labels or deployment."""
from analyze import group, rows, save, decorate, v, fmean, check
from math import sqrt

def features(x,model):
    # All continuous units fixed before fitting. Never use actual hit or future completion times.
    n=x['n']; s=x['side']
    z=[1., float(x['host']=='B'), s, (x['size']-7168)/1024, (x['h0']-2048)/1024,
       n,n*n/10,max(0,n-4),max(0,n-8)]
    for j in (s,1-s):
        z.extend([v(x,'w',j)/100,v(x,'w',j)/n/10])
    if model not in ('W','W_unordered','W_side'):
        for j in (s,1-s):
            for kind in ('age','old','young'):
                a=v(x,kind,j)/1000
                z.extend([a, min(a,.2),min(a,.5), min(a,1.)])
    if model not in ('W','age','W_unordered','W_side'):
        for j in (s,1-s):
            for kind in ('recent100','recent200','recent400','recent800','recent1600','nominal'):
                z.append(v(x,kind,j))
    if model not in ('W','age','history'):
        key='p' if model in ('unordered','W_unordered','W_side','rich') else model
        pair=sorted([v(x,key,j) for j in (s,1-s)])
        for p in pair:
            z.extend([p,p/n, max(0,p-1),max(0,p-3),max(0,p-6)])
        if model not in ('unordered','W_unordered'):
            p=v(x,key,s)
            z.extend([p,p/n, max(0,p-1),max(0,p-3),max(0,p-6)])
            if model=='rich':
                sign=int(p==pair[1])-int(p==pair[0])
                z.extend([sign,sign*n,sign*int(n>=4),sign*int(pair[1]-pair[0]>=2),
                          sign*v(x,'age',s)/1000,sign*v(x,'w',s)/100])
    return z

def fit(train,model):
    """Ordinary squared error with a fixed tiny diagonal stabilizer, no tuning or test labels."""
    k=len(features(train[0],model))
    g=[[0.]*(k+1) for _ in range(k)]
    for x in train:
        row=features(x,model)+[x['ttft']]
        for i,a in enumerate(row[:-1]):
            if not a:continue
            dest=g[i]
            for j in range(i,k+1):dest[j]+=a*row[j]
    for i in range(k):
        g[i][i]+=.0001
        for j in range(i):g[i][j]=g[j][i]
    for i in range(k):
        pivot=max(range(i,k),key=lambda r:abs(g[r][i]))
        g[i],g[pivot]=g[pivot],g[i]
        d=g[i][i]
        check(abs(d)>1e-10,'singular fit')
        g[i]=[t/d for t in g[i]]
        for j in range(k):
            if j!=i:
                a=g[j][i]
                g[j]=[b-a*c for b,c in zip(g[j],g[i])]
    return [r[-1] for r in g]

def main():
    parts={}
    for x in rows('ties137.csv.gz'):
        if x['policy']=='shortest' and x['n']>=2 and x['h0']==x['h1']:
            decorate(x)
            parts.setdefault(x['stage_id'],[]).append(x)
    train=parts.pop('B70')
    check(len(train)==8875 and len(set(r['seed'] for r in train))==40,'train count')
    output=[]
    for model in ('W','age','history','unordered','p','p10','p50','W_unordered','W_side','rich'):
        beta=fit(train,model)
        for stage,test in sorted(parts.items()):
            check(set(x['seed'] for x in test).isdisjoint(x['seed'] for x in train),'shared seed')
            for x in test:
                pred=sum(a*b for a,b in zip(beta,features(x,model)))
                x[model+'_err']=pred-x['ttft']
            slices=[('all',test),('P_different',[x for x in test if not x['eqp']]),
                    ('P_equal',[x for x in test if x['eqp']])]
            for name in ('2','3','4+'):
                slices.append(('diff_'+name,[x for x in test if not x['eqp'] and x['stratum']==name]))
            for key in ('host','stratum','scene'):
                slices.extend((k[0],g) for k,g in group(test,(key,)))
            for name,xs in slices:
                err=[x[model+'_err'] for x in xs]
                diffs=[fmean(abs(x[model+'_err'])-abs(x['history_err']) for x in g)
                       for k,g in group(xs,('host','rep'))] if model not in ('W','age','history') else []
                ordered=[fmean(abs(x['p_err'])-abs(x['unordered_err']) for x in g)
                         for k,g in group(xs,('host','rep'))] if model=='p' else []
                output.append(dict(train='B70',n_train=len(train),test=stage,subset=name,model=model,
                         n=len(xs),mae=fmean(abs(e) for e in err),rmse=sqrt(fmean(e*e for e in err)),
                         blocks=len(diffs) or None,blocks_better_vs_history=sum(d<0 for d in diffs) if diffs else None,
                         blocks_better_vs_unordered=sum(d<0 for d in ordered) if ordered else None))
                if name=='all':print(stage,model,len(xs),*(round(output[-1][k],2) for k in ('mae','rmse')),output[-1]['blocks_better_vs_history'],len(diffs))
    save('prediction.csv',output)
if __name__=='__main__':main()
