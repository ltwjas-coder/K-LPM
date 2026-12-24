"""Independent A0 comparison on old states. Read archives as data only. No submission."""
import argparse, csv, hashlib, io, json, sys, zipfile
from collections import Counter, defaultdict
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path.insert(0,str(HERE.parent/'M1'/'src'))
from analysis_m1 import projected
import router
M1=HERE.parent/'M1'/'klpm_m1.zip'
M1SHA='548326faf9709bf454564daa8790ffed61d73dcb99704e8f5aab2e5e4325cf4c'
SHA137=dict(A='12c6865bfd6918f8d6606fb4b5fb4aa1fc58f5c459b6005a02272937d424024b',
            B='078cf64696ea48e00958be2f1d0beacf9b63db658a00b6f19aa2a146de51cf4c')
PLANS={'137':('tie137','1.37',1372,2,20,('shortest','split','guard_bayes')),
       '138':('factor138','1.38',138,1,16,('shortest','short_split','rotate','split')),
       'M1':('m1hw','M1','M1',1,16,('S','H','W','HW'))}
SCENES=('poisson_fixed','poisson_mix','burst_mix')
KEY='stage host policy scene rep seed lag_ms'.split()
FIELDS=('n tie idle one one_early one_phase one_phase_parity one_phase_early one_phase_old '
        'one_phase_pick one_phase_cache_move one_phase_cache_against old_move old_same_hit '
        'cache_only idle_gain busy_gain busy_veto busy_keep same_hit_progress a1_move').split()
EXTRA=('a1_vs_H a1_vs_HW veto_q11 progress_q11 progress_deeper m2b_scope '
       'm2b_phase m2b_parity_lead m2b_early_lead m2b_W_lead m2b_W_changes '
       'm2b_W_away m2b_W_toward m2b_W_phase_equal m2b_W_HW_diff '
       'exact_boundary_events tie_boundary_events').split()


def need(ok,why):
    if not ok:raise ValueError(why)


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def key(row):
    return tuple(str(row[k]) for k in KEY)


def reference(path):
    with zipfile.ZipFile(path) as z:
        info=z.getinfo('A0_counts.csv')
        need(info.file_size<2_000_000 and z.namelist().count(info.filename)==1,'A0 member')
        # Do not import or execute any code from the attachments.
        rows=csv.DictReader(io.StringIO(z.read(info).decode('utf-8-sig'),newline=''))
        need(rows.fieldnames==KEY+FIELDS,'A0 scheme')
        ref={}
        for row in rows:
            need(key(row) not in ref,'A0 duplicate key')
            ref[key(row)]={k:int(row[k]) for k in FIELDS}
    need(len(ref)==1080,'A0 row count')
    return ref


def check_trial(g,profile):
    need('synthetic' not in g and (g['warm'],g['measure'])==(30,90),'unexpected journal')
    result={ms:Counter({k:0 for k in FIELDS+EXTRA}) for ms in (0,10,50)}
    hist={}
    seen=set()
    last=0
    policy=g['spec']['policy']
    for i,r in enumerate(g['rows']):
        cut=r['cut']
        need(r['i']==i and r['status']=='ok' and last<=cut<=r['start']<=r['first']<=r['end']<=r['published'],
             'require successful, ordered trace including warmup')
        for j in r['feedback']:
            prev=hist.pop(j)
            need(last<=prev['published']<=cut,'feedback chronology')
            seen.add((prev['family'],prev['version'],prev['side']))
        groups=[[],[]]
        work=[0.,0.]
        for prev in hist.values():
            side=prev['side']
            need(prev['published']>=cut,'unapplied event')
            groups[side].append(prev)
            work[side]+=prev['own'][side]
        q=list(map(len,groups))
        f,v=r['family'],r['version']
        hits=[3072 if (f,v,j) in seen else router.initial(f,v,j) for j in range(2)]
        own=[router.interp(profile['target_ms'],8192-r['size']+hit) for hit in hits]
        need((q,hits,own,[x/8 for x in work])==(r['q'],r['hits'],r['own'],r['work']),'M1 feature mismatch')
        s,h,w,hw=[projected(r,p) for p in ('S','H','W','HW')]
        t=q[0]==q[1]
        need(s==r['shortest'] and hw==(s if not t else r['bycost'] if q[0] else r['byhit']),'endpoints')
        need(h==(r['byhit'] if t else s),'M1 H vs hit preference')
        observed={'shortest':s,'short_split':hw,'S':s,'H':h,'W':w,'HW':hw}
        if policy in observed:need(r['side']==observed[policy],'logged side')
        if 30_000_000_000<=r['due']-g['origin']<120_000_000_000:
            for ms,x in result.items():
                x['n']+=1
                cutoff=cut-ms*1_000_000
                boundaries=sum(prev['first']==cutoff for prev in hist.values())
                x['exact_boundary_events']+=boundaries
                if not t:continue
                x['tie']+=1
                x['tie_boundary_events']+=boundaries
                x['idle']+=int(not q[0])
                p=[sum(prev['first']>=cutoff for prev in group) for group in groups]
                c=1-s
                equal=hits[0]==hits[1]
                # Lexicographic comparisons are NOT used. Each component must be no worse.
                dh,dp=hits[c]-hits[s],p[s]-p[c]
                a1=c if min(dh,dp)>=0 and max(dh,dp)>0 else s
                veto=(h!=s and a1==s)
                progress=(a1!=s and equal)
                x['old_move']+=hw!=s
                x['old_same_hit']+=hw!=s and equal
                x['cache_only']+=h!=s
                x['idle_gain']+=h!=s and not q[0]
                x['busy_gain']+=h!=s and q[0]>0
                x['busy_veto']+=veto
                x['busy_keep']+=q[0]>0 and h!=s and h==a1
                x['same_hit_progress']+=progress
                x['a1_move']+=a1!=s
                x['a1_vs_H']+=a1!=h
                x['a1_vs_HW']+=a1!=hw
                x['veto_q11']+=veto and q[0]==1
                x['progress_q11']+=progress and q[0]==1
                x['progress_deeper']+=progress and q[0]>1
                if q[0]!=1:continue
                early=min((0,1),key=lambda side:groups[side][0]['cut'])
                x['one']+=1
                x['one_early']+=s==early
                if equal:
                    x['m2b_scope']+=1
                    x['m2b_W_changes']+=w!=s
                    x['m2b_W_HW_diff']+=w!=hw
                    x['m2b_W_phase_equal']+=w!=s and p[0]==p[1]
                if p[0]==p[1]:continue
                lead=p.index(0)
                x['one_phase']+=1
                x['one_phase_parity']+=s==lead
                x['one_phase_early']+=early==lead
                x['one_phase_old']+=hw==lead
                x['one_phase_pick']+=r['side']==lead
                x['one_phase_cache_move']+=hw!=s and h!=s
                x['one_phase_cache_against']+=hw!=s and h!=s and s==lead
                if equal:
                    x['m2b_phase']+=1
                    x['m2b_parity_lead']+=s==lead
                    x['m2b_early_lead']+=early==lead
                    x['m2b_W_lead']+=w==lead
                    x['m2b_W_away']+=w!=s and s==lead
                    x['m2b_W_toward']+=w!=s and w==lead
        last=cut
        hist[i]=r
    need(set(hist)==set(g['tail']) and len(hist)==len(g['tail']),'tail')
    for x in result.values():
        need(x['a1_vs_H']==x['busy_veto']+x['same_hit_progress'],'A1 partition')
        need(x['progress_q11']==x['m2b_phase']-x['m2b_parity_lead'],'M2B opportunity')
        need(x['m2b_W_changes']==x['m2b_W_away']+x['m2b_W_toward']+x['m2b_W_phase_equal'],'W partition')
    return result


def audit(name,base,ref):
    prefix,exp,stage,slot,reps,pols=PLANS[name]
    need(digest(M1)==M1SHA,'frozen M1')
    with zipfile.ZipFile(M1) as package:
        for fn in ('router.py','analysis_m1.py','design.py'):
            # The English edition changes report strings. Pin both editions.
            original = package.read(fn)
            local = (M1.parent/'src'/fn).read_bytes()
            if fn == 'analysis_m1.py':
                need((hashlib.sha256(original).hexdigest(),hashlib.sha256(local).hexdigest()) ==
                     ('51999a5182c9814f01b8c94b78daba34476a850dc02844b7c9ab29756209b5f6', 'e7f82187a3e034cdf8048216751645e43b4e418a4a50dd04fdc239e7540a0916'), 'report mismatch')
            else:
                need(local == original,'source mismatch')
    profiles,_,_=router.frozen(M1)
    records=[]
    for lab in 'AB':
        path,=base.glob(f'{prefix}_{lab}_*_summary.zip')
        sha=digest(path)
        if name=='137':need(sha==SHA137[lab],'1.37 source hash')
        print(path.name,sha,flush=True)
        with zipfile.ZipFile(path) as z:
            need(len(z.namelist())==len(set(z.namelist())) and sum(i.file_size for i in z.infolist())<1536*1024**2,'archive bounds')
            st=json.loads(z.read('state.json'))
            need(st['experiment']==exp and st['node']==lab and st['state']=='COMPLETED' and not st['errors'],'state')
            folder=f'slot{slot:02d}/'
            info=json.loads(z.read(folder+'result.json'))
            expected={(p,sc,i) for p in pols for sc in SCENES for i in range(reps)}
            need(info['stage']==stage and info['state']=='OK' and info['host']==lab and
                 info['strict_blocks']==info['blocks']==len(expected),'unclean stage')
            with z.open(folder+'raw/ledger.jsonl') as stream:
                for line in stream:
                    g=json.loads(line)
                    sp=g['spec']
                    need(sp['stage']==stage and sp['load']==70,'trial')
                    expected.remove((sp['policy'],sp['scenario'],sp['rep']))
                    for ms,x in check_trial(g,profiles[lab,8]).items():
                        row=dict(stage=stage,host=lab,policy=sp['policy'],scene=sp['scenario'],
                                 rep=sp['rep'],seed=sp['seed'],lag_ms=ms,**x)
                        if ref is not None:
                            old=ref.pop(key(row))
                            need(all(row[k]==old[k] for k in FIELDS),'different counts '+str(key(row)))
                        records.append(row)
            need(not expected,'missing trials')
    if ref is not None:
        need(not ref,'unmatched A0 rows')
        print('Matched',len(records),'rows x',len(FIELDS),'counters')
    return records


def aggregate(records):
    bins=defaultdict(Counter)
    for r in records:
        for host,scene in (('AB','all'),(r['host'],'all'),('AB',r['scene'])):
            bins[r['stage'],host,r['policy'],scene,r['lag_ms']].update({k:r[k] for k in FIELDS+EXTRA})
    return [dict(stage=s,host=h,policy=p,scene=sc,lag_ms=m,**x) for (s,h,p,sc,m),x in sorted(bins.items())]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment',choices=PLANS.keys())
    parser.add_argument('--base',type=Path,default=Path('D:/klpm-results'))
    parser.add_argument('--a0',type=Path,default=Path.home()/'Downloads'/'KLPM-A0-replay.zip')
    parser.add_argument('--out',type=Path)
    a=parser.parse_args()
    ref=reference(a.a0) if a.experiment=='137' else None
    records=audit(a.experiment,a.base,ref)
    totals=aggregate(records)
    for x in totals:
        if x['host']=='AB' and x['scene']=='all' and not x['lag_ms']:print(x)
    if a.out:
        with a.out.open('x',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(totals[0]))
            w.writeheader()
            w.writerows(totals)


if __name__=='__main__':main()
