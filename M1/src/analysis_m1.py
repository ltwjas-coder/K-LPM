"""Reconstruct online M1 trials from raw journals with the trusted local package."""
import json, csv, zipfile
from pathlib import Path
from statistics import fmean
from collections import defaultdict
import design as d, router, traffic, stats_m1, window129 as window
from router import require

def save(dest,file,rows):
    if not rows:return
    with (dest/file).open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def read(z,n):return json.loads(z.read(n))

def kind(r):
    if r['status']=='drop':return 'drop'
    a,b=r['q']
    return 'idle' if a==b==0 else 'busy_tie' if a==b else 'unequal'

def projected(r,pol):
    """Recompute an action independently of the online selector, on this logged state."""
    a,b=r['q']
    turn=r['i']%2
    if a!=b:return int(a>b)
    if pol=='S' or (a==0 and pol=='W'):return turn
    if a==0:v=[-h for h in r['hits']]
    elif pol=='W':v=r['work']
    elif pol=='H':v=r['own']
    elif pol=='HW':v=[x+y for x,y in zip(r['own'],r['work'])]
    else:raise ValueError('policy')
    return turn if v[0]==v[1] else int(v[0]>v[1])


def progress_metrics(log):
    """Post-run phase audit. First timestamps and future completions never enter routing."""
    counts=dict(n11=0,older=0,previous_two=0,parity_older=0,same_hit_n11=0,
                one_returned=0,chose_returned=0,parity_returned=0,phase_unknown=0,
                same_hit_one_returned=0,same_hit_chose_returned=0,
                proj_S_HW=0,proj_H_HW=0,proj_S_H=0,proj_S_W=0,proj_W_HW=0,
                changed_idle=0,changed_busy_equal=0,changed_busy_unequal=0,
                changed_lower_hit=0,near_tie_changes=0)
    pending={}
    for r in log['rows']:
        for idx in r['feedback']:pending.pop(idx)
        if r['status']=='drop':continue
        pending[r['i']]=r
        if not d.WARM*10**9<=r['due']-log['origin']<(d.WARM+d.MEASURE)*10**9:continue
        if r['q'][0]!=r['q'][1]:
            require(r['side']==int(r['q'][0]>r['q'][1]),'non-short choice')
            continue
        choices={p:projected(r,p) for p in d.TEST}
        same=r['hits'][0]==r['hits'][1]
        for u,v in EDGES+(('S','HW'),):
            counts['proj_'+u+'_'+v]+=choices[u]!=choices[v]
        if choices['S']!=choices['HW']:
            label='idle' if not r['q'][0] else ('busy_equal' if same else 'busy_unequal')
            counts['changed_'+label]+=1
            counts['changed_lower_hit']+=r['hits'][choices['HW']]<max(r['hits'])
            counts['near_tie_changes']+=abs(r['simple'][0]-r['simple'][1])<1e-6
        if r['q']!=[1,1]:continue
        prev=sorted((p for j,p in pending.items() if j!=r['i']),key=lambda x:x['side'])
        require([p['side'] for p in prev]==[0,1],'bad in-flight state')
        counts['n11']+=1
        counts['same_hit_n11']+=same
        counts['previous_two']+=sorted(p['i'] for p in prev)==[r['i']-2,r['i']-1]
        early=int(prev[0]['cut']>prev[1]['cut'])
        counts['older']+=r['side']==early
        counts['parity_older']+=early==choices['S']
        if not all('first' in p for p in prev):
            counts['phase_unknown']+=1
            continue
        first=[p['first']<=r['cut'] for p in prev]
        if sum(first)==1:
            counts['one_returned']+=1
            counts['chose_returned']+=first[r['side']]
            counts['parity_returned']+=first[choices['S']]
            counts['same_hit_one_returned']+=same
            counts['same_hit_chose_returned']+=same and first[r['side']]
    require(sum(counts[k] for k in ('changed_idle','changed_busy_equal','changed_busy_unequal'))==
            counts['proj_S_HW'],'projection mismatch')
    return counts


def progress_summary(rows):
    notes=['','Descriptive progress checks. Denominators count observations on each policy trajectory.']
    for p in d.TEST:
        sub=[r for r in rows if r['policy']==p]
        def total(k):return sum(r[k] for r in sub)
        def ratio(a,b):return f'{total(a)}/{total(b)}' if total(b) else 'no valid samples'
        notes.append(f"{p}  One in flight per side, chose earlier dispatch {ratio('older','n11')}, "
                     f"only one first token returned, chose that replica {ratio('chose_returned','one_returned')}, "
                     f"same measure with equal predicted hits {ratio('same_hit_chose_returned','same_hit_one_returned')}, "
                     f"unknown phase {total('phase_unknown')} cases.")
        notes.append(f"  Projected S and HW disagree in {total('proj_S_HW')} states, "
                     f"including busy ties with equal predicted hits {total('changed_busy_equal')} cases.")
    notes+=['First-token times are retrospective. A replica may still be decoding. These shares do not measure accuracy. '
            'Projected actions cannot reveal latency on the unchosen side.']
    return notes

def conditions(lab,log):
    out=[]
    spec=log['spec']
    groups=defaultdict(list)
    for r in log['rows']:
        if r['status']=='drop':continue
        require(r['side']==projected(r,spec['policy']),'unexpected factorial rule')
        if not d.WARM*10**9<=r['due']-log['origin']<(d.WARM+d.MEASURE)*10**9:continue
        groups[kind(r),r['hits'][0]!=r['hits'][1]].append(r)
    for (queue,unequal),g in groups.items():
        good=[r for r in g if r['status']=='ok']
        tt=[(r['first']-r['due'])/1e6 for r in good]
        out.append(dict(host=lab,**spec,queue=queue,different_hits=unequal,dispatched=len(g),
            completed=len(tt),mean_ms=fmean(tt) if tt else None,p99_ms=traffic.quantile(tt,.99),
            hits=fmean(r['hit'] for r in good) if good else None,
            low_hits=sum(r['hits'][r['side']]<max(r['hits']) for r in g),
            higher_simple=sum(r['simple'][r['side']]>min(r['simple']) for r in g),
            different_from_H=sum(r['side']!=projected(r,'H') for r in g),
            differ_shortest=sum(r['side']!=r['shortest'] for r in g)))
    return out

EDGES=(('S','H'),('H','HW'),('S','W'),('W','HW'))

def divergences(lab,group):
    """Align the same ordinal arrivals. Never treat outcomes as unobserved alternatives."""
    by={g['spec']['policy']:g for g in group}
    require(len(group)==4 and set(by)==set(d.TEST),'policy quartet')
    keys=('stage','rep','load','scenario','seed')
    spec={k:group[0]['spec'][k] for k in keys}
    def trajectory(g):
        return [(r['due']-g['origin'],r['family'],r['version'],r['size']) for r in g['rows']]
    ref=trajectory(group[0])
    for g in group[1:]:
        require(all(g['spec'][k]==spec[k] for k in keys) and trajectory(g)==ref,'arrival pairing')
    out=[]
    def fields(p,r):
        ok=r['status']=='ok'
        q=r.get('q')
        return {p+'_'+k:v for k,v in dict(side=r.get('side'),status=r['status'],kind=kind(r),
            q0=q[0] if q else None,q1=q[1] if q else None,total=sum(q) if q else None,
            predicted=r.get('predicted'),hit=r['hit'] if ok else None,reason=r.get('reason'),
            ttft_ms=(r['first']-r['due'])/1e6 if ok else None).items()}
    for x,y in EDGES:
        left,right=by[x]['rows'],by[y]['rows']
        for scope in ('whole','scored'):
            base=dict(host=lab,**spec,baseline=x,candidate=y,scope=scope)
            j=next((i for i,(a,b) in enumerate(zip(left,right)) if
                    (scope=='whole' or ref[i][0]>=d.WARM*10**9) and
                    'side' in a and 'side' in b and a['side']!=b['side']),None)
            for k in range(j,min(j+33,len(left))) if j is not None else [None]:
                blank=dict(status='drop')
                a,b=(left[k],right[k]) if k is not None else (blank,blank)
                row=dict(**base,first_i=j,i=k,lag=None if k is None else k-j,
                    seconds=ref[k][0]/1e9 if k is not None else None,
                    scored=ref[k][0]>=d.WARM*10**9 if k is not None else None,
                    candidate_changes_baseline_side=projected(a,y)!=a['side'] if 'side' in a else None,
                    **fields('base',a),**fields('new',b))
                if k is None:
                    for key in list(row):
                        if key.startswith(('base_','new_')):row[key]=None
                row['saving_ms']=(row['base_ttft_ms']-row['new_ttft_ms']
                                  if a['status']==b['status']=='ok' else None)
                out.append(row)
    return out

def node(path,launcher,profiles,tab,notes):
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(launcher) as src:
        require(len(z.namelist())==len(set(z.namelist())) and
                sum(f.file_size for f in z.infolist())<1536*1024**2,'archive bounds')
        require(z.testzip() is None,'bad CRC')
        for n in src.namelist():require(z.read(n)==src.read(n),'local and archived versions differ: '+n)
        st=read(z,'state.json')
        lab=st['node']
        require(lab in ('A','B') and st['experiment']=='M1' and
                st['deadline_epoch']==st['submitted_epoch']+window.BUDGET and
                st['sampling_deadline_epoch']==st['deadline_epoch']-window.RESERVE and
                st['target_trials']==d.TOTAL,'unexpected run')
        notes.append(f"{lab}  {st['state']}  recorded {st['total_trials']} trials  {st.get('errors',[])}")
        require(st['state']=='COMPLETED' and not st['errors'],'run incomplete: '+lab)
        result=read(z,'result.json')
        require(result==st['result'] and result['host']==lab and
                st['total_trials']==result['total_trials']==result['target_trials']==d.TOTAL and
                result['planned_slots']==result['finished_slots']==st['finished_slots']==1 and
                result['state']=='COMPLETED' and not result['error'] and
                result['deadline_epoch']==st['deadline_epoch'],'check run status')
        plan=d.slots(lab)
        require(read(z,'schedule.json')==plan,'schedule')
        env=read(z,'environment.json')
        require(env['label']==lab and env['sglang']=='1.0.0' and env['tp']==4 and
                env['gpu_groups']==['0,1,2,3','4,5,6,7'] and env['schedule_policy']=='lpm' and
                env['model_dtype']=='bfloat16' and env['context_length']==8320,'environment')
        cfg=plan[0]
        fold='slot01/'
        require(read(z,fold+'settings.json')==cfg,'slot settings')
        info=read(z,fold+'result.json')
        rt=read(z,fold+'runtime.json')
        require(all(info[k]==v for k,v in cfg.items()) and info['formal_started'] and not info['error'] and
                all(rt[k]==cfg[k] for k in ('stage','slot','host','mode','cap','limit')) and
                rt['disable_overlap_schedule'] and rt['chunked_prefill_size']==-1 and rt['overlay'] and
                [r['cuda'] for r in rt['replicas']]==env['gpu_groups'] and
                all(r['observed']['schedule_policy']=='lpm' for r in rt['replicas']),'runtime')
        cap=read(z,fold+'capacity.json')
        require(cap['clients']==16 and cap['duration']==30 and 15<=cap['completed']<=1000 and
                cap['rps']==cap['completed']/30,'capacity')
        order=d.order(lab,'M1')
        rows,groups,events,quartet=[],[],[],[]
        with z.open(fold+'raw/ledger.jsonl') as stream:
            for i,line in enumerate(stream):
                require(i<len(order),'out of schedule')
                spec=order[i]
                log=json.loads(line)
                require('synthetic' not in log,'simulated data')
                v=traffic.validate(log,spec,cap['rps']*spec['load']/100,profiles[lab,8],tab)
                require(v['completed']>0,'no successful response')
                rows.append(dict(host=lab,capacity_rps=cap['rps'],**v))
                groups.extend(conditions(lab,log))
                rows[-1].update(progress_metrics(log))
                quartet.append(log)
                if len(quartet)==4:
                    events.extend(divergences(lab,quartet))
                    quartet.clear()
        require(info['state']=='OK' and len(rows)==info['blocks']==info['valid_blocks']==len(order)==d.TOTAL and
                info['strict_blocks']==sum(r['failed_fraction']==0 for r in rows) and not quartet,'stage incomplete')
        notes.append(f"{lab}  two-replica calibration {cap['rps']:.3f} requests/s, target {cap['rps']*.7:.3f} requests/s.")
        return lab,rows,groups,events

def combined(launcher,paths,dest):
    dest=Path(dest)
    d.selfcheck()
    profiles,tab,_=router.frozen(launcher)
    notes=['KLPM M1  Two-host ablation of current cache savings and in-flight costs on ties']
    errors=[]
    parts={}
    for i,path in enumerate(paths):
        try:
            lab,rr,gg,ee=node(path,launcher,profiles,tab,notes)
            require(lab not in parts,'duplicate host')
            parts[lab]=(rr,gg,ee)
        except Exception as e:errors.append(f'Archive {i+1}  {type(e).__name__} {str(e)[:200]}')
    clean=set(parts)==set('AB') and not errors
    if not clean:
        notes+=['Incomplete or unverified host data. No formal comparison.']+errors
    else:
        rows,groups,events=([v for h in 'AB' for v in parts[h][i]] for i in range(3))
        count=sum(r['offered'] for r in rows)
        failed=sum(r['offered']-r['completed'] for r in rows)
        warm=sum(r['warm_failures'] for r in rows)
        notes.append(f'Across both hosts, {len(rows)} trials passed trace and decision checks. Scored {count:,} requests with '
                     f'{failed:,} failures. Warm-up failures {warm:,}.')
        try:
            save(dest,'trials.csv',rows)
            save(dest,'ties.csv',groups)
            save(dest,'trajectories.csv',events)
            notes+=stats_m1.analyze(rows,dest)
            notes+=['','Observed routing states. Queue length counts in-flight requests visible to the router.']
            for policy in d.TEST:
                selected=[r for r in rows if r['policy']==policy]
                def tot(key):return sum(r[key] for r in selected)
                notes.append(f"{policy}  Chose busier replica with unequal queues {tot('chose_long')}/{tot('unequal')}, "
                    f"overrode parity on ties {tot('tie_vs_rotate')}/{tot('idle')+tot('equal_busy')}, "
                    f"chose fewer predicted hits with both idle and predictions unequal {tot('idle_low')}/{tot('idle_diff')}, "
                    f"chose higher cost on nonempty ties {tot('busy_costly')}/{tot('equal_busy')}.")
            notes+=progress_summary(rows)
        except Exception as e:
            clean=False
            notes.insert(0,'Analysis incomplete. Withhold conclusions. '+str(e)[:300])
    with (dest/'report.txt').open('x',encoding='utf-8-sig') as f:
        f.write('\n'.join(notes)+'\n')
    return clean
