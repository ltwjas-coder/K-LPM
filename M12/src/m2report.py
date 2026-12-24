"""Use local launcher code only. Rebuild every snapshot before aggregating."""
import json,zipfile,hashlib,os,math,re
from pathlib import Path
from collections import defaultdict
from statistics import fmean,median,stdev
from random import Random
import router,design,traffic,m2a,m2online,m2design as m,analysis_m1
from router import require
from analysis_m1 import save

def avg(v):
    a=list(v)
    return fmean(a) if a else None
def fmt(x):
    return 'no valid samples' if x is None else f'{x:.3f}'
def read(z,n):return json.loads(z.read(n))

def check_segment(log,s,solo):
    a,b,t=log['rows']
    origin=min(a['due'],b['due'])
    gap=solo['gaps'][s['gap']]
    long=s['long_side']
    for i,x in enumerate((a,b,t)):
        require(x['i']==i and x['side']==[long,1-long,long if s['target_long'] else 1-long][i]
                and x['due']==origin+[gap*(1-s['long_first']),gap*s['long_first'],gap+solo['after']][i]
                and x['due']<=x['start']<x['first']<=x['ended'] and x['completion_tokens']==16
                and x['n']==[8192,6144,8192][i] and 0<=x['hit']<=x['n'],'segment')
    return dict(**s,ttft_ms=(t['first']-t['due'])/1e6,send_ms=(t['first']-t['start'])/1e6,
            hit=t['hit'],long_hit=a['hit'],short_hit=b['hit'],gap_ms=gap/1e6,
            lag_ms=(t['start']-t['due'])/1e6,long_ahead_ms=(b['start']-a['start'])/1e6,
            both_live=all(x['start']<=t['start']<x['ended'] for x in (a,b)),
            long_first_seen=a['first']<t['start'],short_first_seen=b['first']<t['start'],
            order_ok=(a['start']<b['start'])==bool(s['long_first']),target_side=t['side'],target_i=2)

def validate(log,s,rate,profile,table):
    origin=log['origin'];rows=log['rows'];events=log['events']
    require(log['rate']==rate and type(origin)==int and origin>0 and log['errors']==[],'event quality')
    plan=design.trace(s,rate)
    require(len(plan)==len(rows),'trace size')
    state=m2online.State(s,len(plan),profile,table)
    stamps={};delays=[]
    prior=0
    for j,(seq,i,side,kind,at,pub,ok) in enumerate(events):
        require(seq==j and 0<=i<len(rows) and at<=pub and pub>=prior and (i,kind) not in stamps
            and side==rows[i]['side'],'event order or side')
        prior=pub
        stamps[i,kind]=(at,pub,ok)
        if kind=='first':delays.append((pub-at)/1e6)
    prior=0;scope=[]
    for i,(r,(dt,f,v,n)) in enumerate(zip(rows,plan)):
        cut=r['cut'];snap=r['snapshot']
        require((r['i'],r['family'],r['version'],r['size'])==(i,f,v,n) and not r['broken'] and
                abs(r['due']-origin-dt)<=1 and cut>=max(prior,r['due']),'arrival')
        state.consume(events,snap,cut)
        if snap<len(events):require(events[snap][5]>=cut,'missed publication')
        if len(state.starts)>=traffic.MAXQ:
            require(r['status']=='drop' and 'side' not in r,'drop')
            prior=cut
            continue
        scored=dt>=design.WARM*10**9
        expect=state.choose(i,f,v,n,cut,scored,False)
        require(all(r[k]==val for k,val in expect.items()),'decision replay')
        require(r['status'] in ('ok','late','error') and r['decision_ns']>=0,'status')
        prior=cut+r['decision_ns']
        at,pub,ok=stamps[i,'done']
        require(at>=prior and ok==(r['status']=='ok'),'completion')
        if r['status']!='error':
            require(prior<=r['start']<r['first']<=r['end']<=at and r['tokens']==16 and 1<=r['initial']<=16
                    and 0<=r['hit']<=n and (r['end']<=origin+150*10**9)==ok,'response')
            require(stamps[i,'first'][0]==r['first'] and stamps[i,'first'][1]<=at,'first-token event')
        if scored:scope.append(r)
    state.consume(events,len(events),10**30)
    require(not state.starts and state.target==log['target'],'tail')
    scored=[r for r in rows if r['due']>=origin+30*10**9]
    good=[r for r in scored if r['status']=='ok']
    require(bool(good),'no successful requests')
    tt=[(r['first']-r['due'])/1e6 for r in good]
    out=dict(**s,offered_rate=rate,offered=len(scored),completed=len(good),failed=len(scored)-len(good),
        warm_failed=sum(r['status']!='ok' and r['due']<origin+30*10**9 for r in rows),
        mean_ms=fmean(tt),p99_ms=traffic.quantile(tt,.99),mean_hit=fmean(r['hit'] for r in good),
        slo=sum(v<=2000 for v in tt)/len(scored),capped_ms=(sum(min(v,2000) for v in tt)+
            2000*(len(scored)-len(good)))/len(scored),
        rps=sum(r['status']=='ok' and 30e9<=r['end']-origin<120e9 for r in rows)/90,
        eligible=sum(r['eligible'] for r in scope),changed=sum(r['base']!=r['side'] for r in scope),
        decision_us=avg(r['decision_ns']/1000 for r in scope),first_publish_p99_ms=traffic.quantile(delays,.99))
    if s['stage']=='M2C':
        i=state.target
        r=rows[i] if i is not None else None
        ok=r and r['status']=='ok'
        out.update(target_i=i,target_side=r['side'] if r else None,assign=r['gate'] if r else None,
           trigger_s=(r['due']-origin)/1e9-30 if r else None,n=r['q'][0] if r else None,
           p_gap=abs(r['p'][0]-r['p'][1]) if r else None,w_gap=abs(r['work'][0]-r['work'][1]) if r else None,
           target_status=r['status'] if r else None,target_ms=(r['first']-r['due'])/1e6 if ok else None,
           target_hit=r['hit'] if ok else None,forecast=r['predicted'] if r else None,
           target_capped=min(2000,(r['first']-r['due'])/1e6) if ok else 2000 if r else None)
    return out

def check_stage(z,lab,stage,profile,table):
    plan=[s for s in m.schedule(lab) if s['stage']==stage]
    data=[]
    if stage=='M2A':
        solo=read(z,'solo.json')
        require(m2a.derive(solo['samples'])==(solo['gaps'],solo['after']),'solo calibration')
    else:
        cap=read(z,stage+'_capacity.json')
        require(cap['rps']==cap['completed']/30 and cap['duration']==30 and cap['clients']==16
                and 15<=cap['completed']<=1000,'calibration')
    with z.open(stage+'.jsonl') as stream:
        for j,line in enumerate(stream):
            x=json.loads(line)
            require('synthetic' not in x and x['spec']==plan[j],'schedule')
            data.append(check_segment(x,plan[j],solo) if stage=='M2A' else
                        validate(x,plan[j],cap['rps']*70/100,profile,table))
    require(len(data)==m.LENGTH[stage],'incomplete '+stage)
    return data

def batch_info(z,rt,rows):
    # Only optional dispatch observations. Keep each TP rank separate.
    for r in rows:
        r.update(scheduler_seen=None,batch_seen=None,tagged_members=None,tp_views=0)
    targets={(r['namespace'],r['target_i']):r for r in rows if r['target_i'] is not None}
    for name in z.namelist():
        if not re.fullmatch('service'+str(rt['attempt'])+r'/lpm-[AB]/\d+\.jsonl',name):continue
        seen=set()
        with z.open(name) as f:
            for line in f:
                try:
                    kind,stamp,tags=json.loads(line)
                    for tag in tags:
                        if not tag or tuple(tag) not in targets:continue
                        key=tuple(tag)
                        r=targets[key]
                        if kind=='receive' and r['scheduler_seen'] is None:r['scheduler_seen']=stamp
                        if kind=='batch' and key not in seen:
                            seen.add(key)
                            r['tp_views']+=1
                            if r['batch_seen'] is None:r.update(batch_seen=stamp,tagged_members=json.dumps(tags))
                except (TypeError,ValueError,KeyError):continue

def summarize(stage,rows,dest):
    save(dest,stage+'.csv',rows)
    notes=[]
    if stage=='M2A':
        groups=defaultdict(dict)
        for r in rows:groups[r['host'],r['rep'],r['gap'],r['long_side'],r['long_first']][r['target_long']]=r['ttft_ms']
        delta={k:v[1]-v[0] for k,v in groups.items()}
        early=fmean(v for k,v in delta.items() if k[-1])
        late=fmean(v for k,v in delta.items() if not k[-1])
        notes.append(f"M2A  {len(rows)} pilot segments, both background requests active at target dispatch in {sum(r['both_live'] for r in rows)}."
                     f" Long minus short replica, long dispatched first {early:+.2f} ms, long dispatched second {late:+.2f} ms. All assignments included.")
        notes.append(f"Order achieved in {sum(r['order_ok'] for r in rows)}, target batch recorded in {sum(bool(r['tp_views']) for r in rows)}. Pilot only.")
    else:
        fail=sum(r['failed'] for r in rows)
        warm=sum(r['warm_failed'] for r in rows)
        notes.append(f"{stage}  {len(rows)} trials, scored failures {fail}, warm-up failures {warm}. Average per-trial first-token publication lag at P99 is "
                     f"{fmt(avg(r['first_publish_p99_ms'] for r in rows))} ms.")
        if fail or warm:notes.append('Failures occurred. Review 2 s capped waits, failures and throughput before interpreting performance.')
    if stage=='M2B':
        sets=defaultdict(dict)
        for r in rows:sets[r['host'],r['rep'],r['scenario']][r['policy']]=r
        for v in sets.values():
            require(set(v)==set(m.ARMS) and len({(r['offered'],r['seed'],r['offered_rate']) for r in v.values()})==1,'M2B pairing')
        pairs=[]
        for arm in m.ARMS:
            sub=[r for r in rows if r['policy']==arm]
            notes.append(f"{arm}  mean TTFT {fmean(r['mean_ms'] for r in sub):.3f} ms, eligible scored requests "
                         f"{sum(r['eligible'] for r in sub)}, deviations from parity {sum(r['changed'] for r in sub)}.")
        for left,right in [('fair','parity'),('work','older')]:
            arrays=[]
            for lab in 'AB':
                arr=[]
                for rep in range(m.NREP):
                    diff=fmean(sets[lab,rep,k][left]['mean_ms']-sets[lab,rep,k][right]['mean_ms'] for k in design.SCENARIOS)
                    pairs.append(dict(host=lab,rep=rep,left=left,right=right,delta_ms=diff))
                    arr.append(diff)
                arrays.append(arr)
            rng=Random(1402026)
            draws=sorted((sum(rng.choices(arrays[0],k=m.NREP))+sum(rng.choices(arrays[1],k=m.NREP)))/(2*m.NREP) for _ in range(16000))
            notes.append(f"{left} − {right}  {fmean(sum(arrays,[])):+.3f} ms, 97.5% two-sided interval "
                         f"[{draws[199]:+.3f}, {draws[-200]:+.3f}]. Positive favors the right arm.")
        save(dest,'M2B_pairs.csv',pairs)
    elif stage=='M2C':
        strata=[]
        for gate in ('age','both'):
            sub=[r for r in rows if r['gate']==gate and r['target_i'] is not None]
            notes.append(f"{gate}  triggered in {len(sub)}/32 trials, target failures {sum(r['target_status']!='ok' for r in sub)}, "
                         f"with batch records {sum(bool(r['tp_views']) for r in sub)}.")
            for arm in ('low','high'):
                g=[r for r in sub if r['assign']==arm]
                vals=[r['target_ms'] for r in g if r['target_ms'] is not None]
                notes.append(f"  {arm} assigned {len(g)}, successful {len(vals)}, target TTFT standard deviation "
                             f"{fmt(stdev(vals) if len(vals)>1 else None)} ms, capped mean {fmt(avg(r['target_capped'] for r in g))} ms.")
            for lab in 'AB':
                for sc in ('poisson_fixed','burst_mix'):
                    group=[r for r in sub if r['host']==lab and r['scenario']==sc]
                    part=dict(gate=gate,host=lab,scenario=sc,planned=8,triggered=len(group))
                    for arm in ('low','high'):
                        g=[r for r in group if r['assign']==arm]
                        times=[r['target_ms'] for r in g if r['target_ms'] is not None]
                        part[arm+'_n']=len(g)
                        part[arm+'_ok']=len(times)
                        part[arm+'_ms']=avg(times)
                        part[arm+'_cap']=avg(r['target_capped'] for r in g)
                    for key in ('ms','cap'):
                        h,l=part['high_'+key],part['low_'+key]
                        part['R_minus_L_'+key]=h-l if h is not None and l is not None else None
                    strata.append(part)
        save(dest,'M2C_strata.csv',strata)
        notes.append('M2C estimates feasibility and variance only. Trials without triggers are retained. See M2C_strata.csv.')
    return notes

def combined(archive,paths,dest):
    notes=['M1 → M2A → M2B → M2C  two-host verification']
    both={};old=[];passed=True
    with zipfile.ZipFile(archive) as launch:
        expected=read(launch,'manifest.json')
        original=launch.read('klpm_m1.zip')
    require(hashlib.sha256(original).hexdigest()==m.M1HASH,'original M1')
    # Use a separate output location for the immutable previous-phase package.
    frozen=dest/'klpm_m1.zip'
    frozen.write_bytes(original)
    for path in paths:
        with zipfile.ZipFile(path) as z:
            require(len(z.namelist())==len(set(z.namelist())) and sum(i.file_size for i in z.infolist())<2*1024**3 and z.testzip() is None,'archive')
            st=read(z,'state.json')
            lab=st['node']
            require(lab in ('A','B') and lab not in both and st['experiment']=='M12' and
                    read(z,'manifest.json')==expected,'wrong host, experiment or version')
            notes.append(f"{lab} {st['state']} {st['completed']} {st['error']}")
            both[lab]=path
            if st['state']!='COMPLETED':passed=False
            prior=[n for n in z.namelist() if re.fullmatch('m1hw_'+lab+r'_\d{8}_\d{6}_summary\.zip',n)]
            if len(prior)==1:
                out=path.parent/prior[0]
                data=z.read(prior[0])
                if out.exists() or out.is_symlink():
                    require(not out.is_symlink() and out.read_bytes()==data,'M1 collision')
                else:
                    with out.open('xb') as f:f.write(data)
                old.append(out)
    md=dest/'M1'
    md.mkdir()
    ok=analysis_m1.combined(frozen,old,md)
    notes.append('M1 two-host verification '+('passed. See M1/report.txt.' if ok else 'failed. See M1/report.txt.'))
    passed=passed and ok
    profiles,tab,_=router.frozen(frozen)
    for stage in m.LENGTH:
        rows=[]
        try:
            for lab in 'AB':
                with zipfile.ZipFile(both[lab]) as z:
                    st=read(z,'state.json')
                    require(st['completed'].get(stage)==m.LENGTH[stage],'stage incomplete '+lab)
                    env=read(z,'environment.json')
                    rt=read(z,'runtime.json')
                    require(env['label']==rt['host']==lab and env['tp']==4 and env['sglang']=='1.0.0'
                       and env['context_length']==8320 and env['model_dtype']=='bfloat16' and
                       env['gpu_groups']==[r['cuda'] for r in rt['replicas']]==['0,1,2,3','4,5,6,7']
                       and rt['stage']=='M2' and rt['cap']==8 and rt['limit']==24576 and rt['overlay']
                       and rt['disable_overlap_schedule'] and rt['chunked_prefill_size']==-1 and
                       all(r['observed']['schedule_policy']=='lpm' for r in rt['replicas']),'environment')
                    require(read(z,'schedule.json')==m.schedule(lab),'plan')
                    part=check_stage(z,lab,stage,profiles[lab,8],tab)
                    if stage!='M2B':batch_info(z,rt,part)
                    rows.extend(part)
            notes+=['']+summarize(stage,rows,dest)
        except Exception as e:
            passed=False
            notes.append(stage+' lacks a complete two-host comparison. '+type(e).__name__+' '+str(e)[:200])
    notes.insert(1,'All stages replayed successfully.' if passed else 'Some stages are incomplete or failed verification. Use only individually verified stages.')
    (dest/'report.txt').write_text('\n'.join(notes)+'\n',encoding='utf-8-sig')
    print('\n'.join(notes))
    return passed
