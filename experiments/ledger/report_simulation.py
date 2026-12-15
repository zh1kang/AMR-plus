"""Print the second-pass simulation tables from simulation.json (simulate_realvuln.py).

    python3 evals/ledger/report_simulation.py simulation.json
"""
import json, statistics as st, sys
sim=json.load(open(sys.argv[1])); p=sim['recognition_rate']
runs=sim['runs']; repos=sorted({r['repo'] for r in runs})
RULES=['random','smallest_first','code_first','keywords','near_flagged','near_assigned','keywords_near_flagged']
def short(r): return r.replace('realvuln-','').replace('vc-claude-code-seeded-v2-','').replace('vc-codex-high-seeded-v3-','')
def cell(pool,tag,rule,kind):
    per=[]
    for repo in repos:
        rs=[r for r in runs if r['repo']==repo]
        g=[]; c=[]
        for r in rs:
            x=r['sim'][pool][tag][rule]; reach=x['reachable']
            g.append((reach*(p[repo] if kind=='expected' else 1))/r['labels']); c.append(x['cost_usd']/r['cost_usd'])
        per.append((repo,st.mean(g),st.mean(c)))
    return per
print('second replicate (mean over planned runs, then repos):')
sr=[]
for repo in repos:
    rs=[r for r in runs if r['repo']==repo and r['second_replicate']['gain'] is not None]
    sr.append((repo,st.mean(r['second_replicate']['gain']/r['labels'] for r in rs),st.mean(r['second_replicate']['cost_ratio'] for r in rs)))
for repo,g,c in sr: print(f'  {short(repo):22s} +{g*100:5.1f} pts at {c:4.2f}x')
print(f'  MEAN +{st.mean(x[1] for x in sr)*100:.1f} pts at {st.mean(x[2] for x in sr):.2f}x')
print('baseline recall (planned runs):', round(st.mean(st.mean(r['found']/r['labels'] for r in runs if r['repo']==repo) for repo in repos),3))
for pool in ('unread','unassigned'):
  for kind in ('reachable','expected'):
    print(f'\n== pool={pool} {kind} gain in recall points, mean over repos (cost as x first run)')
    print(f"{'rule':24s}"+''.join(f"{t:>14s}" for t in ['0.1','0.25','0.5','1.0','2.0','all']))
    for rule in RULES:
        out=[]
        for tag in ['0.1','0.25','0.5','1.0','2.0','all']:
            per=cell(pool,tag,rule,kind); out.append(f"{st.mean(x[1] for x in per)*100:5.1f} @{st.mean(x[2] for x in per):4.2f}x")
        print(f"{rule:24s}"+''.join(f"{o:>14s}" for o in out))

print('\n== per repository, pool=unassigned, rule=keywords (reachable / expected recall points, cost as x first run)')
print(f"{'repository':22s} {'recog.':>6s} {'coverage-missed':>15s} {'pool files':>10s} | {'second replicate':>16s} | {'budget 0.25x':>20s} | {'whole pool':>20s}")
for repo in repos:
    rs = [r for r in runs if r['repo'] == repo]
    m = lambda f: st.mean(f(r) for r in rs)
    srs = [r for r in rs if r['second_replicate']['gain'] is not None]
    def k(tag):
        return (m(lambda r: r['sim']['unassigned'][tag]['keywords']['reachable'] / r['labels'] * 100),
                m(lambda r: r['sim']['unassigned'][tag]['keywords']['cost_usd'] / r['cost_usd']))
    a, b = k('0.25'), k('all')
    print(f"{short(repo):22s} {p[repo]:6.2f} {m(lambda r: r['coverage_missed'] / r['labels'] * 100):14.1f}% "
          f"{m(lambda r: r['sim']['unassigned']['pool_files']):10.0f} | "
          f"+{st.mean(r['second_replicate']['gain'] / r['labels'] * 100 for r in srs):4.1f} @{st.mean(r['second_replicate']['cost_ratio'] for r in srs):4.2f}x | "
          f"{a[0]:5.1f} / {a[0] * p[repo]:4.1f} @{a[1]:4.2f}x | {b[0]:5.1f} / {b[0] * p[repo]:4.1f} @{b[1]:4.2f}x")
