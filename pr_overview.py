#!/usr/bin/env python3
"""Rebuilds the PR overview page from live GitHub data. Works for whichever account `gh` is logged in to."""
import time, datetime, fnmatch, html, json, os, re, subprocess, sys
CFG = os.path.expanduser(os.environ.get('GH_PR_OVERVIEW_CONFIG', '~/.config/gh-pr-overview/config.json'))
try:
    with open(CFG, encoding='utf-8') as f: C = json.load(f)
except FileNotFoundError: C = {}
except ValueError as x: sys.exit(f'{CFG} is not valid JSON: {x}')
DATA = os.path.expanduser('~/.local/share/gh-pr-overview')
def desktop():
    try: d = subprocess.run(['xdg-user-dir', 'DESKTOP'], capture_output=True, text=True).stdout.strip()
    except OSError: d = ''
    d = d or os.path.expanduser('~/Desktop')
    return d if os.path.isdir(d) else os.path.expanduser('~')
OUT = os.path.expanduser(C.get('output') or os.path.join(desktop(), 'PR-Overview.html'))
ME = ''  # the login of the active gh account, set in main()
K = C.get('split_repo'); NAMES = C.get('names', {}); AREAS = C.get('areas', {}); BOTS = set(C.get('review_bots', []))
FOLDERS = C.get('folders', {}); REPOS = C.get('repo_reviewers', {}); ASSIGN = C.get('assign', {}); NOTES = C.get('notes', {}); ALIAS = C.get('copy_as', {})
SUGGEST = C.get('suggest_by', ['requested', 'folders', 'last_touched', 'repo', 'reviewed'])
KEYS = {'output', 'names', 'review_bots', 'suggest_by', 'folders', 'repo_reviewers', 'assign', 'split_repo', 'areas', 'default_area', 'copy_as', 'notes',
        'hide_repos', 'copy_message', 'waiting_days', 'merged_filter', 'auto_fix', 'jira', 'slack'}
if set(C) - KEYS: sys.exit(f'{CFG}: unknown setting {", ".join(sorted(set(C) - KEYS))}')
if set(SUGGEST) - {'requested', 'folders', 'last_touched', 'repo', 'reviewed'}: sys.exit(f'{CFG}: unknown word in suggest_by')
# PRs somebody is fixing right now: {"repo#n": {"sha": head when the work began, "t": unix time, "what": text}}.
# An entry stops counting once a new commit is pushed, or after four hours, so a forgotten one cannot lie for long.
WORK = os.path.join(DATA, 'working.json')
# With "done" it is the last result of an agent, shown as a note until the next push.
def entry(repo, n, head):
    try:
        with open(WORK, encoding='utf-8') as f: w = json.load(f).get(f'{repo}#{n}')
    except (OSError, ValueError): return {}
    return w if w and w['sha'] == head else {}
def working(repo, n, head):
    w = entry(repo, n, head)
    return w['what'] if w and not w.get('done') and time.time() - w['t'] < 4 * 3600 else None
MERGED = '''query($q:String!){search(query:$q,type:ISSUE,first:50){nodes{... on PullRequest{number title url mergedAt repository{name}}}}}'''
LIST = '''query($q:String!,$c:String){search(query:$q,type:ISSUE,first:100,after:$c){issueCount pageInfo{hasNextPage endCursor} nodes{... on PullRequest{
id updatedAt mergeable headRefOid reviewDecision commits(last:1){nodes{commit{statusCheckRollup{state}}}}}}}}'''
QUERY = '''query($ids:[ID!]!){nodes(ids:$ids){... on PullRequest{
id number title url isDraft mergeable headRefOid baseRefName createdAt repository{name owner{login} isArchived}
reviews(last:100){nodes{id state body authorAssociation author{login __typename}}}
comments(last:30){nodes{id authorAssociation author{login __typename}}}
reviewThreads(last:100){nodes{isResolved comments(last:1){nodes{id authorAssociation author{login __typename}}}}} latestReviews(first:50){nodes{state author{login __typename}}}
latestOpinionatedReviews(first:50){nodes{state commit{oid} author{login __typename}}}
reviewRequests(first:20){nodes{requestedReviewer{... on User{login}}}} files(first:60){nodes{path additions deletions}}
commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100){pageInfo{hasNextPage endCursor} nodes{__typename ... on CheckRun{name status conclusion startedAt} ... on StatusContext{context state createdAt}}}}}}}}}}'''
MORE = '''query($o:String!,$r:String!,$n:Int!,$c:String){repository(owner:$o,name:$r){pullRequest(number:$n){commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100,after:$c){pageInfo{hasNextPage endCursor}
nodes{__typename ... on CheckRun{name status conclusion startedAt} ... on StatusContext{context state createdAt}}}}}}}}}}'''

def gh(*a):
    for wait in (5, 15, 30, 0):  # GitHub often drops the TLS handshake
        try: r = subprocess.run(['gh', *a], capture_output=True, text=True, encoding='utf-8', timeout=90)
        except FileNotFoundError: sys.exit('The GitHub command line tool is missing: https://cli.github.com')
        except subprocess.TimeoutExpired: err = 'no answer within 90 seconds'
        else:
            if not r.returncode: return r.stdout
            err = r.stderr[:300]
            if 'auth login' in err or 'HTTP 401' in err: break
        time.sleep(wait)
    sys.exit('GitHub query failed: ' + err)

def gql(query, **v):
    a = []
    for k, x in v.items():
        if x is not None: a += ['-F' if isinstance(x, int) else '-f', f'{k}={x}']
    return json.loads(gh('api', 'graphql', '-f', 'query=' + query, *a))['data']

def fetch():
    """All open PRs. GitHub allows 5000 points an hour and a full look at 15 PRs costs 16, so only PRs that changed are loaded in full."""
    seen, c = [], None
    while True:
        s = gql(LIST, q=f'is:pr is:open author:{ME} sort:created-desc', c=c)['search']; seen += s['nodes']
        if not s['pageInfo']['hasNextPage']: break
        c = s['pageInfo']['endCursor']
    if len({p['id'] for p in seen}) != s['issueCount']: sys.exit(f'incomplete: {len(seen)} of {s["issueCount"]}')
    try:
        with open(CACHE, encoding='utf-8') as f: old = json.load(f)
    except (OSError, ValueError): old = {}
    now = time.time(); cache = {p['id']: old[p['id']] for p in seen if p['id'] in old}
    todo = [p for p in seen if stale(p, cache.get(p['id']), now)]
    for i in range(0, len(todo), 15):
        part = {p['id']: p for p in todo[i:i + 15]}
        got = json.loads(gh('api', 'graphql', '-f', 'query=' + QUERY, *(x for k in part for x in ('-f', f'ids[]={k}'))))['data']['nodes']
        for p in got: cache[p['id']] = {'was': part[p['id']], 't': now, 'pr': {**p, 'checks': checks(p)}}
    os.makedirs(DATA, exist_ok=True); tmp = f'{CACHE}.{os.getpid()}'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(cache, f)
    os.replace(tmp, CACHE)
    prs = [cache[p['id']]['pr'] for p in seen]
    return [p for p in prs if not any(fnmatch.fnmatch(p['repository']['owner']['login'] + '/' + p['repository']['name'], g) for g in C.get('hide_repos', []))]

def stale(p, e, now):
    """Changed, checks running, or ten minutes old: a resolved thread or one more failed check does not show in the short list."""
    if not e or e['was'] != p or now - e['t'] > 600: return True
    roll = p['commits']['nodes'] and p['commits']['nodes'][0]['commit']['statusCheckRollup']
    return p['mergeable'] == 'UNKNOWN' or bool(roll) and roll['state'] in ('PENDING', 'EXPECTED') and now - e['t'] > 150

def checks(p):
    if 'checks' in p: return p['checks']
    roll = p['commits']['nodes'][0]['commit']['statusCheckRollup'] if p['commits']['nodes'] else None
    if not roll: return []
    ctx = roll['contexts']; out = list(ctx['nodes'])
    while ctx['pageInfo']['hasNextPage']:
        d = gql(MORE, o=p['repository']['owner']['login'], r=p['repository']['name'], n=p['number'], c=ctx['pageInfo']['endCursor'])
        ctx = d['repository']['pullRequest']['commits']['nodes'][0]['commit']['statusCheckRollup']['contexts']; out += ctx['nodes']
    return out

def newest(nodes):
    last = {}
    for c in nodes:
        n = c.get('name') or c.get('context'); t = c.get('startedAt') or c.get('createdAt') or ''
        s = c.get('conclusion') or c.get('status') or c.get('state') or ''
        if n not in last or t >= last[n][0]: last[n] = (t, s)
    return last
def unfinished(nodes): return any(s in RUNNING for n, (_, s) in newest(nodes).items() if n != 'Tests held for review')
RUNNING = ('IN_PROGRESS', 'QUEUED', 'PENDING', 'WAITING', 'EXPECTED', 'REQUESTED', '')

def ci_state(nodes):
    last = newest(nodes); held = last.pop('Tests held for review', ('', ''))[1] in ('PENDING', 'EXPECTED')
    bad = [n for n, (_, s) in last.items() if s in ('FAILURE', 'ERROR', 'TIMED_OUT', 'CANCELLED', 'STARTUP_FAILURE', 'ACTION_REQUIRED')]
    if bad: return 'red', 'Failed: ' + ', '.join(bad[:2]) + (f' +{len(bad)-2}' if len(bad) > 2 else '')
    if any(s in RUNNING for _, s in last.values()): return 'run', 'Running'
    return ('held', 'Full tests held') if held else ('ok', 'Green') if last else ('none', 'No checks')

def human(a): return bool(a) and a['__typename'] == 'User' and a['login'] != ME and not isbot(a)
def isbot(a): return bool(a) and (a['__typename'] == 'Bot' or a['login'] in BOTS or bool(re.search(r'[-_](bot|agent)$', a['login'], re.I)))
def when(t): return datetime.datetime.fromisoformat(t.replace('Z', '+00:00'))
def nm(l): return NAMES.get(l, l)

def by_folder(repo, files):
    """The person whose folders hold most of the changed files. Per file the longest matching pattern decides."""
    votes = {}
    for f in files:
        path = f'{repo}/{f}'
        fit = [g for g in FOLDERS if fnmatch.fnmatch(path, g) or path.startswith(g.rstrip('/') + '/')]
        if fit: who = FOLDERS[max(fit, key=len)]; votes[who] = votes.get(who, 0) + 1
    return [nm(max(votes, key=votes.get))] if votes else []

TOUCHED = os.path.join(DATA, 'touched.json')
CACHE = os.path.join(DATA, 'prs.json')
def last_touched(p, cache):
    """Who last changed the PR's biggest files on its base branch, you and bots left out. Asked once per commit."""
    key = p['url'] + ' ' + p['headRefOid']
    if key not in cache:
        files = sorted(p['files']['nodes'], key=lambda f: -(f['additions'] + f['deletions']))[:8]; votes = {}
        if files:
            q = 'query($o:String!,$r:String!,$b:String!' + ''.join(f',$p{i}:String!' for i in range(len(files))) + '){repository(owner:$o,name:$r){object(expression:$b){... on Commit{' + \
                ''.join(f'h{i}:history(first:15,path:$p{i}){{nodes{{author{{user{{login}}}}}}}} ' for i in range(len(files))) + '}}}}'
            got = gql(q, o=p['repository']['owner']['login'], r=p['repository']['name'], b=p['baseRefName'], **{f'p{i}': f['path'] for i, f in enumerate(files)})
            for h in ((got['repository'] or {}).get('object') or {}).values():
                who = next((u['login'] for c in h['nodes'] if (u := c['author']['user']) and human({'__typename': 'User', **u})), None)
                if who: votes[who] = votes.get(who, 0) + 1
        cache[key] = max(votes, key=votes.get) if votes else None
    return cache[key]

def person(repo, n, req, seen, files, last=None):
    if f'{repo}#{n}' in ASSIGN: return nm(ASSIGN[f'{repo}#{n}'])
    split = [C['default_area']] if repo == K and 'default_area' in C else []
    found = {'requested': req, 'folders': by_folder(repo, files) or split, 'last_touched': [nm(last)] if last else [],
             'repo': [nm(REPOS[repo])] if repo in REPOS else [], 'reviewed': sorted(map(nm, seen))}
    return next((found[s][0] for s in SUGGEST if found[s]), 'No reviewer yet')

def row(p, touched):
    repo, n = p['repository']['name'], p['number']; op = p['latestOpinionatedReviews']['nodes']
    A = [r for r in op if r['state'] == 'APPROVED']; CR = [r for r in op if r['state'] == 'CHANGES_REQUESTED']
    hum = [nm(r['author']['login']) for r in A if human(r['author'])]; hcr = [nm(r['author']['login']) for r in CR if human(r['author'])]
    bot = 'yes' if any(isbot(r['author']) for r in A) else 'changes' if any(isbot(r['author']) for r in CR) else 'no'
    seen = {r['author']['login'] for k in ('reviews', 'latestReviews', 'latestOpinionatedReviews') for r in p[k]['nodes'] if human(r['author'])}
    req = [nm(r['requestedReviewer']['login']) for r in p['reviewRequests']['nodes'] if (r['requestedReviewer'] or {}).get('login') and not isbot({'__typename': 'User', **r['requestedReviewer']})]
    ci = ci_state(checks(p)); conf = p['mergeable'] == 'CONFLICTING'; arch = p['repository']['isArchived']
    now_cr = any((r['commit'] or {}).get('oid') == p['headRefOid'] for r in CR)
    b = 'draft' if p['isDraft'] else 'fix' if conf or ci[0] == 'red' or now_cr else 'all' if hum and (bot == 'yes' or bot == 'no' and not BOTS) and ci[0] == 'ok' and not hcr else 'wait'
    todo = ['Archived repo, cannot be merged.'] if arch else (['Resolve the merge conflict.'] if conf else []) + (['Fix the failing checks.'] if ci[0] == 'red' else []) + (['Work through the requested changes.'] if now_cr else [])
    if not todo and CR: todo = ['Changed since the last change request: needs a new review.']
    elif not todo and not hum and p['repository']['owner']['login'] != ME: todo = ['Needs a human review.']
    w = working(repo, n, p['headRefOid'])
    if w: b = 'work'; todo = ['Being fixed: ' + w + '.']
    done = entry(repo, n, p['headRefOid'])
    if done.get('done'): todo += ['Agent: ' + done['what'].rstrip('.') + '.']
    note = ' '.join(todo + [NOTES.get(f'{repo}#{n}', '')]).strip()
    own = p['repository']['owner']['login'] == ME
    last = last_touched(p, touched) if 'last_touched' in SUGGEST and not own and not arch else None
    days = (datetime.datetime.now(datetime.timezone.utc) - when(p['createdAt'])).days
    who = 'own' if own else person(repo, n, req, seen, [f['path'] for f in p['files']['nodes']], last)
    return dict(repo=repo, n=n, t=p['title'], u=p['url'], hum=hum, hcr=hcr, bot=bot, ci=ci, conf=conf, b=b, who=who, own=own, arch=arch, note=note, req=req, seen=bool(seen), draft=p['isDraft'], last=nm(last) if last else '', days=0 if own or arch or seen or p['isDraft'] else days)

e = html.escape
LABEL = {'all': 'Approved and green', 'work': 'Being fixed now', 'fix': 'Needs a fix', 'wait': 'Waiting', 'draft': 'Draft'}
def chip(c, t): return f'<span class="c {c}">{e(t)}</span>'
def tr(r):
    h = (chip('ok', ', '.join(r['hum'])) if r['hum'] else '') + (chip('red', 'Changes: ' + ', '.join(r['hcr'])) if r['hcr'] else '')
    h = h or chip('none', 'Reviewed before' if r['seen'] else 'No review yet')
    bt = {'yes': chip('ok', 'Approved'), 'changes': chip('red', 'Changes'), 'no': chip('none', 'None')}[r['bot']]
    ask = f'<small>Asked: {e(", ".join(r["req"]))}</small>' if r['req'] else ''
    if r['last']: ask += f'<small>Last touched by {e(r["last"])}</small>'
    if r['days'] >= C.get('waiting_days', 7): ask += f'<small class="old">No review for {r["days"]} days</small>'
    return (f'<tr data-b="{r["b"]}" data-nh="{int(not r["seen"])}"><td>{chip("b-"+r["b"], LABEL[r["b"]])}</td><td><a href="{e(r["u"])}"><b>{r["n"]}</b> {e(r["t"])}</a><small>{e(r["u"])}</small></td>'
            f'<td>{h}{ask}</td><td>{bt}</td><td>{chip(*r["ci"])}{chip("red","Conflict") if r["conf"] else ""}</td><td>{e(r["note"])}</td></tr>')
def table(title, sub, head, trs):
    trs = ''.join(trs)
    return f'<section><h2>{e(title)} <span>{e(sub)}</span></h2><div class="w"><table><thead><tr>{head}</tr></thead><tbody>{trs}</tbody></table></div></section>' if trs else ''
def section(title, sub, rs):
    o = {'all': 0, 'work': 1, 'fix': 2, 'wait': 3, 'draft': 4}; rs = sorted(rs, key=lambda r: (o[r['b']], r['n']))
    return table(title, sub, '<th>Status<th>Pull request<th>Human<th>Bot<th>CI<th>What is next', map(tr, rs))
def card(who, sub, rs):
    rs = sorted(rs, key=lambda r: (r['repo'] != K, r['repo'], r['n'])); msg = C.get('copy_message', '{links}').replace('{name}', who)
    ready = [r['u'] for r in rs if not r['draft']]; dr = [r['u'] for r in rs if r['draft']]
    return (f'<div class="card" data-r="{e(chr(10).join(ready))}" data-d="{e(chr(10).join(dr))}" data-m="{e(msg)}"><h3>{e(who)} <span>{e(sub)}</span></h3>'
            f'<textarea readonly rows="5" aria-label="Links for {e(who)}"></textarea><div class="cf"><button class="copy">Copy links</button><span class="k"></span></div></div>')

CSS = ''':root{color-scheme:light dark;--bg:#f5f7f8;--p:#fff;--ink:#17242b;--mut:#5b6b74;--ln:#dde4e7;--ac:#0b6472;--ok:#17663a;--okb:#dff3e6;--rd:#a3261d;--rdb:#fbe4e1;--am:#7a5200;--amb:#fbeecb;--nb:#e9eef0}
@media(prefers-color-scheme:dark){:root{--bg:#10181c;--p:#172227;--ink:#e6edf0;--mut:#9db0b9;--ln:#2a3940;--ac:#6cc7d6;--ok:#93dcae;--okb:#17392a;--rd:#ffaea5;--rdb:#47201d;--am:#f0cd7c;--amb:#41330f;--nb:#25343a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}main{max-width:1320px;margin:auto;padding:36px 24px 72px}h1{font-size:30px;line-height:1.2;margin:0 0 6px}p{margin:0;color:var(--mut)}.old{color:var(--rd);font-weight:600}
.bar{position:sticky;top:0;z-index:2;background:var(--bg);display:flex;flex-wrap:wrap;gap:8px;padding:18px 0 14px}button,input[type=search]{font:inherit;color:inherit;background:var(--p);border:1px solid var(--ln);border-radius:8px;padding:7px 13px}button{cursor:pointer}button[aria-pressed=true],.copy{background:var(--ac);border-color:var(--ac);color:var(--bg)}input[type=search]{flex:1;min-width:180px}:focus-visible{outline:2px solid var(--ac);outline-offset:2px}
section{margin-top:26px}h2{font-size:19px;margin:0 0 9px}h2 span,h3 span{font-weight:400;color:var(--mut);font-size:15px;margin-left:6px}.w{overflow-x:auto;background:var(--p);border:1px solid var(--ln);border-radius:10px}table{width:100%;min-width:1060px;border-collapse:collapse;table-layout:fixed}th{text-align:left;font-size:13px;font-weight:600;color:var(--mut);padding:9px 12px;border-bottom:1px solid var(--ln)}td{padding:11px 12px;vertical-align:top;border-top:1px solid var(--ln);overflow-wrap:anywhere}tbody tr:first-child td{border-top:0}
th:nth-child(1){width:150px}th:nth-child(3){width:150px}th:nth-child(4){width:105px}th:nth-child(5){width:185px}th:nth-child(6){width:260px}a{color:var(--ink);text-decoration:none}a b{color:var(--ac);margin-right:4px}a:hover{text-decoration:underline}small{display:block;color:var(--mut);font-size:12.5px;margin-top:3px}
.c{display:inline-block;font-size:13px;line-height:1.35;padding:3px 8px;border-radius:6px;background:var(--nb);color:var(--mut);margin:0 4px 4px 0}.ok,.b-all{background:var(--okb);color:var(--ok)}.red,.b-fix{background:var(--rdb);color:var(--rd)}.b-work{background:var(--ac);color:var(--bg)}.run,.held,.b-wait{background:var(--amb);color:var(--am)}[hidden]{display:none!important}.b-ask,.b-open{background:var(--rdb);color:var(--rd)}
nav{display:flex;gap:6px;margin-bottom:22px}nav a{padding:6px 14px;border-radius:8px;border:1px solid var(--ln);background:var(--p)}nav a[aria-current]{background:var(--ac);border-color:var(--ac);color:var(--bg)}ol{margin:0;padding-left:20px}ol a{text-decoration:underline}.dn{display:block;font-size:13px;padding:2px 9px;margin-top:4px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:14px;margin-top:12px}.card{background:var(--p);border:1px solid var(--ln);border-radius:10px;padding:14px;min-width:0}h3{font-size:16px;margin:0 0 8px}textarea{width:100%;resize:vertical;font:12.5px/1.6 ui-monospace,monospace;color:inherit;background:var(--bg);border:1px solid var(--ln);border-radius:6px;padding:8px;white-space:pre;overflow:auto}.cf{display:flex;align-items:center;gap:10px;margin-top:8px}.k{color:var(--mut)}label{display:inline-flex;gap:7px;align-items:center;margin-top:8px}@media(max-width:620px){.cards{grid-template-columns:1fr}}@media print{.bar{display:none}}'''
JS = '''const $=(s,r=document)=>[...r.querySelectorAll(s)],q=$("input[type=search]")[0],dr=$("#dr")[0];
let st={f:"",q:"",d:false};try{st={...st,...JSON.parse(decodeURIComponent(location.hash.slice(1)))}}catch(e){}
function save(){history.replaceState(null,"","#"+encodeURIComponent(JSON.stringify(st)))}
function go(){const s=st.q.toLowerCase();$("section:not(.m)").forEach(x=>{let k=0;$("tbody tr",x).forEach(r=>{const v=(!st.f||(st.f=="nh"?r.dataset.nh=="1":r.dataset.b==st.f))&&(x.querySelector("h2").textContent+r.textContent).toLowerCase().includes(s);r.hidden=!v;k+=v});x.hidden=!k});
$("[data-f]").forEach(b=>{const f=b.dataset.f;b.setAttribute("aria-pressed",f==st.f);$("b",b)[0].textContent=$("tr[data-b]").filter(r=>!f||(f=="nh"?r.dataset.nh=="1":r.dataset.b==f)).length});
$(".card").forEach(c=>{const l=[c.dataset.r,st.d?c.dataset.d:""].filter(Boolean).join("\\n");c.querySelector("textarea").value=l?c.dataset.m.replace("{links}",()=>l):"";const n=l?l.split("\\n").length:0;c.querySelector(".k").textContent=n+(n==1?" PR":" PRs");c.querySelector(".copy").disabled=!n;c.hidden=!n})}
$("[data-f]").forEach(b=>b.onclick=()=>{st.f=b.dataset.f;save();go()});if(q){q.value=st.q;q.oninput=()=>{st.q=q.value;save();go()}}if(dr){dr.checked=st.d;dr.onchange=()=>{st.d=dr.checked;save();go()}}
$(".copy").forEach(b=>b.onclick=async()=>{const t=b.closest(".card").querySelector("textarea");let ok=true;try{await navigator.clipboard.writeText(t.value)}catch(e){t.select();ok=document.execCommand("copy")}b.textContent=ok?"Copied":"Press Ctrl+C";setTimeout(()=>b.textContent="Copy links",1500)});
function age(){const m=Math.floor((Date.now()/1000-TS)/60),a=$("#age")[0];a.textContent=m<1?"just now":m+" min ago";a.className=m>30?"old":"";if(m>30)a.textContent+=", the automatic update is not working"}
age();setInterval(age,30000);let used=0;['keydown','pointerdown','selectionchange'].forEach(t=>document.addEventListener(t,()=>used=Date.now()));setInterval(()=>{if(Date.now()-used>60000)location.reload()},30000);go();'''

def merged_box(ms):
    if not ms: return ''
    li = ''.join(f'<tr><td>{when(m["mergedAt"]).astimezone():%d %b, %H:%M}</td><td><a href="{e(m["url"])}"><b>{e(m["repository"]["name"])} {m["number"]}</b> {e(m["title"])}</a></td></tr>' for m in ms)
    return f'<section class="m"><h2>Merged <span>last two days, {len(ms)} PRs</span></h2><div class="w"><table><tbody>{li}</tbody></table></div></section>'

PAGES = {'pr': ('PRs', os.path.basename(OUT)), 'jira': ('Jira', 'Jira-Overview.html'), 'slack': ('Slack', 'Slack-Overview.html')}
def buttons(rows, labels, extra=''):
    return f'<button data-f="">All <b>{len(rows)}</b></button>{extra}' + ''.join(f'<button data-f="{k}">{v} <b>{sum(r["b"] == k for r in rows)}</b></button>' for k, v in labels.items())
def page(title, tab, lead, top, btn, hint, body, now, js=''):
    nav = ''.join(f'<a href="{e(f)}"{" aria-current=page" if k == tab else ""}>{t}</a>' for k, (t, f) in PAGES.items())
    bar = f'<div class="bar">{btn}<input type="search" placeholder="{e(hint)}" aria-label="Search"></div>' if btn else ''
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{CSS}</style></head><body><main><nav>{nav}</nav><h1>{e(title)}</h1>'
            f'<p>{e(lead)} Updated {now:%d %b %Y, %H:%M} (<span id="age"></span>).</p>{top}{bar}{body}</main><script>const TS={int(now.timestamp())};{JS}{js}</script></body></html>')
def write(tab, doc):
    path = OUT if tab == 'pr' else os.path.join(os.path.dirname(OUT), PAGES[tab][1])
    with open(os.open(path + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f: f.write(doc)
    os.replace(path + '.tmp', path)

def build(rows, now, ms):
    co = [r for r in rows if not r['own']]
    nh = [r for r in co if not r['seen'] and not r['arch']]; who = lambda r: ALIAS.get(r['who'], r['who'])
    people = list(AREAS) + sorted({who(r) for r in nh} - set(AREAS), key=lambda x: (x == 'No reviewer yet', x.lower()))
    sub = AREAS
    cards = ''.join(card(p, sub.get(p, ''), [r for r in nh if who(r) == p]) for p in people)
    btn = buttons(rows, LABEL, f'<button data-f="nh">No human review <b>{sum(not r["seen"] for r in rows)}</b></button>')
    core = [r for r in co if r['repo'] == K]
    S = [section(a, AREAS[a], [r for r in core if r['who'] == a]) for a in AREAS]
    S += [section(x, '', [r for r in co if r['repo'] == x]) for x in sorted({r['repo'] for r in co} - {K})]
    S += [section(x, 'your own repo', [r for r in rows if r['own'] and r['repo'] == x]) for x in sorted({r['repo'] for r in rows if r['own']})]
    top = f'<div style="margin-top:26px"><h2>Copy for review <span>PRs no person has reviewed yet</span></h2><label><input type="checkbox" id="dr"> Include drafts</label><div class="cards">{cards}</div></div>'
    return page('Open pull requests', 'pr', f'All {len(rows)} of your open PRs.', top, btn, 'Search number, title or person', ''.join(S) + merged_box(ms), now)

def markdown(rows, now):
    """The same list for reading on GitHub, which does not show HTML files as pages."""
    t = lambda x: re.sub(r'([|<>\[\]@])', r'\\\1', x)
    out = [f'# Open pull requests\n\nAll {len(rows)} open PRs, {now:%d %b %Y, %H:%M}. ' + ', '.join(f'{v}: {sum(r["b"] == k for r in rows)}' for k, v in LABEL.items()) + '.']
    group = lambda r: r['who'] if r['repo'] == K else r['repo']
    order = list(AREAS)
    for g in sorted({group(r) for r in rows}, key=lambda x: (order.index(x) if x in order else len(order), x)):
        out.append(f'\n## {g}\n\n| Status | Pull request | Human | Bot | CI | What is next |\n|---|---|---|---|---|---|')
        for r in sorted((r for r in rows if group(r) == g), key=lambda r: (list(LABEL).index(r['b']), r['n'])):
            h = ', '.join(r['hum'] + ['changes: ' + x for x in r['hcr']]) or ('reviewed before' if r['seen'] else 'no review yet')
            out.append(f'| {LABEL[r["b"]]} | [{r["repo"]} {r["n"]}]({r["u"]}) {t(r["t"])} | {t(h)} | {r["bot"]} | {t(r["ci"][1])}{", conflict" if r["conf"] else ""} | {t(r["note"])} |')
    return '\n'.join(out) + '\n'

def main():
    global ME
    ME = gh('api', 'user', '-q', '.login').strip(); os.makedirs(DATA, exist_ok=True)
    prs = fetch()
    try:
        with open(TOUCHED, encoding='utf-8') as f: old = json.load(f)
    except (OSError, ValueError): old = {}
    keys = {p['url'] + ' ' + p['headRefOid'] for p in prs}; touched = {k: v for k, v in old.items() if k in keys}
    try: rows = [row(p, touched) for p in prs]
    finally:
        with open(TOUCHED + '.tmp', 'w', encoding='utf-8') as f: json.dump(touched, f)
        os.replace(TOUCHED + '.tmp', TOUCHED)
    now = datetime.datetime.now()
    since = (now - datetime.timedelta(days=2)).strftime('%Y-%m-%d')
    ms = sorted(gql(MERGED, q=f'is:pr is:merged author:{ME} merged:>={since} ' + C.get('merged_filter', ''))['search']['nodes'], key=lambda m: m['mergedAt'], reverse=True)
    doc = build(rows, now, ms)
    if doc.count('<tr data-b') != len(rows): sys.exit('a PR is missing from the page')
    write('pr', doc)
    with open(os.path.join(DATA, 'OVERVIEW.md'), 'w', encoding='utf-8') as f: f.write(markdown(rows, now))
    print(f'{len(rows)} open PRs of {ME} written to {OUT}')
    if '-v' in sys.argv:
        for r in sorted(rows, key=lambda r: (r['who'], r['repo'], r['n'])): print(r['who'], r['repo'], r['n'], 'REVIEWED' if r['seen'] else 'no-review', r['b'], r['ci'][1][:30], sep='|')
    sys.modules['pr_overview'] = sys.modules[__name__]
    import autofix, jira_overview, slack_overview
    auto = '--auto-fix' in sys.argv; failed = []
    for name, job in (('fixing agents', lambda: auto and autofix.start(prs)), ('Jira', lambda: jira_overview.run(rows, auto)), ('Slack', lambda: slack_overview.run(rows, auto))):
        try: job()
        except (Exception, SystemExit) as x: failed.append(f'{name}: {x}')  # one service being down must not stop the others
    if failed: sys.exit('\n'.join(failed))
if __name__ == '__main__': main()
