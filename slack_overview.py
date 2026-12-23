#!/usr/bin/env python3
"""The Slack page: private messages and mentions with their state. Also posts PRs that need a review into `slack.channel`."""
import datetime, os, re, sys, time, urllib.parse
import autofix as a, connect, pr_overview as o

S = o.C.get('slack', {})
POSTED = os.path.join(o.DATA, 'slack-posted.json')
LABEL = {'open': 'Open', 'app': 'From an app', 'ok': 'Answered', 'done': 'Marked done'}
PAGES = 3

def search(query):
    """(messages, complete): the newest up to 300 hits."""
    out = []
    for page in range(1, PAGES + 1):
        m = connect.slack('search.messages', query=query, sort='timestamp', sort_dir='desc', count=100, page=page)['messages']; out += m['matches']
        if page >= m.get('paging', {}).get('pages', 1): return out, True
    return out, False

def thread(m): return urllib.parse.parse_qs(urllib.parse.urlsplit(m.get('permalink', '')).query).get('thread_ts', [m['ts']])[0]
def private(m): c = m['channel']; return bool(c.get('is_im') or c.get('is_mpim')) or c['id'].startswith('D')

def fetch():
    me = connect.secret('slack')['user']; since = (datetime.date.today() - datetime.timedelta(days=S.get('days', 14))).isoformat()
    got = [search(f'{q} after:{since}') for q in ('to:me', f'<@{me}>', 'from:me')]
    return me, {m['channel']['id'] + m['ts']: m for m in got[0][0] + got[1][0]}.values(), got[2][0], all(x[1] for x in got)

def rows_of(me, incoming, mine):
    """One row per private chat, one per mention. Answered means you wrote later in that chat or thread."""
    who = {m['user']: m.get('username') for m in [*incoming, *mine] if m.get('user')}; hide = set(S.get('hide_from', []))
    incoming = [m for m in incoming if m.get('user') != me and m.get('username') not in hide]; chats, out = {}, []
    for m in incoming:
        if private(m): chats.setdefault(m['channel']['id'], []).append(m)
    chat_last, thread_last, chan_last = {}, {}, {}
    for m in mine:
        c = m['channel']['id']; k = (c, thread(m)); t = float(m['ts'])
        chat_last[c] = max(chat_last.get(c, 0), t); thread_last[k] = max(thread_last.get(k, 0), t)
        if thread(m) == m['ts']: chan_last[c] = max(chan_last.get(c, 0), t)
    def add(m, answered, note, where):
        app = not m.get('user') or m['user'] == 'USLACKBOT'
        if app: note = ''
        out.append(dict(id=m['channel']['id'] + m['ts'], b='ok' if answered else 'app' if app else 'open', sender=m.get('username') or 'App', where=where, ts=float(m['ts']), text=clean(m.get('text') or '(no text)', who), u=m.get('permalink', ''), note=note))
    for c, ms in chats.items():
        ms.sort(key=lambda m: float(m['ts'])); last = ms[-1]; new = [m for m in ms if float(m['ts']) > chat_last.get(c, 0)]
        add(last, not new, '' if not new else f'{len(new)} messages since your last answer.' if len(new) > 1 else 'Waiting for your answer.', 'Group chat' if last['channel'].get('is_mpim') else 'Private chat')
    for m in incoming:
        if private(m): continue
        c, t = m['channel']['id'], float(m['ts']); done = thread_last.get((c, thread(m)), 0) > t
        add(m, done, '' if done else 'You wrote in the channel later, not in the thread.' if chan_last.get(c, 0) > t else 'Waiting for your answer.', '#' + m['channel'].get('name', '?'))
    return sorted(out, key=lambda r: (list(LABEL).index(r['b']), -r['ts']))

def clean(text, who):
    text = re.sub(r'<@(\w+)(?:\|([^>]+))?>', lambda m: '@' + (m[2] or who.get(m[1]) or 'someone'), text)
    text = re.sub(r'<(?:[#!][^|>]*|[^|>]+)\|([^>]+)>', r'\1', text); text = re.sub(r'<([^>]+)>', r'\1', text)
    text = text.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')
    return text if len(text) < 400 else text[:400] + '...'

def tr(r):
    e = o.e; link = r['u'] if r['u'].startswith('https://') else '#'
    return (f'<tr data-b="{r["b"]}" data-k="{e(r["id"])}"><td>{o.chip("b-" + r["b"], LABEL[r["b"]])}</td><td><a href="{e(link)}">{e(r["text"])}</a></td><td><b>{e(r["sender"])}</b></td>'
            f'<td>{e(r["where"])}</td><td>{datetime.datetime.fromtimestamp(r["ts"]):%d %b, %H:%M}</td><td>{e(r["note"])}<button class="dn">Done</button></td></tr>')

DONE = '''const DK="slack-done";let dn={};try{dn=JSON.parse(localStorage[DK]||"{}")}catch(e){}
$("tr[data-k]").forEach(r=>{const c=$(".c",r)[0],b0=r.dataset.b,t0=c.textContent,k=r.dataset.k,b=$(".dn",r)[0];function s(){const d=k in dn;r.dataset.b=d?"done":b0;c.className="c b-"+r.dataset.b;c.textContent=d?"Marked done":t0;b.textContent=d?"Undo":"Done"}
b.onclick=()=>{if(k in dn)delete dn[k];else dn[k]=Date.now();for(const x in dn)if(Date.now()-dn[x]>5184e6)delete dn[x];try{localStorage[DK]=JSON.stringify(dn)}catch(e){}s();go()};if(b0=="ok")b.hidden=true;s()});go();'''

def build(rows, complete, now):
    head = '<th>State<th>Message<th>From<th>Where<th>When<th>What is next'
    chats = [r for r in rows if not r['where'].startswith('#')]; men = [r for r in rows if r['where'].startswith('#')]
    body = o.table('Private chats', 'one line per chat, its newest message', head, map(tr, chats)) + o.table('Mentions', 'in channels', head, map(tr, men))
    lead = f'The last {S.get("days", 14)} days.' + ('' if complete else f' There is more than fits: only the newest {PAGES * 100} hits per search are counted.')
    return o.page('Slack messages for me', 'slack', lead, '', o.buttons(rows, LABEL), 'Search text, person or channel', body, now, DONE)

def setup(now, why=''):
    return o.page('Slack messages for me', 'slack', '', f'<div class="card" style="margin-top:22px"><h3>Slack is not connected{o.e(": " + why if why else "")}</h3><ol><li><a href="{o.e(connect.SLACK_APP)}"><b>Create the Slack app</b></a> (everything is filled in), then click "Install to Workspace".</li>'
                  '<li>Under "OAuth &amp; Permissions" copy the "User OAuth Token".</li><li>Run <code>gh pr-overview login slack</code> in a terminal and paste it there.</li></ol></div>', '', '', '', now)

def to_post(pr_rows, posted):
    """PRs ready for a first human review that were not posted yet: not a draft, no conflict, checks green."""
    return [r for r in pr_rows if r['b'] == 'wait' and r['ci'][0] == 'ok' and not (r['own'] or r['arch'] or r['seen'] or r['hcr']) and r['u'] not in posted]

def message(rs):
    esc = lambda t: t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'); ids = S.get('people', {}); out = [S.get('message', 'Ready for review:')]
    for w in sorted({r['who'] for r in rs}):
        name = o.ALIAS.get(w, w); out.append(f'\n*{"<@" + ids[name] + ">" if name in ids else esc(name)}*')
        out += [f'• <{r["u"]}|{esc(r["repo"])} {r["n"]}> {esc(r["t"])}' for r in rs if r['who'] == w]
    return '\n'.join(out)

def post(pr_rows):
    rs = to_post(pr_rows, a.update(POSTED, lambda s: s))
    if not rs: return
    # Written down first: after an unclear answer a missing post is better than the same post every minute. A clear no is tried again.
    a.update(POSTED, lambda s: {**s, **{r['u']: time.time() for r in rs}})
    try: connect.slack('chat.postMessage', post={'channel': S['channel'], 'text': message(rs), 'unfurl_links': False})
    except (connect.Refused, connect.LoginError):
        a.update(POSTED, lambda s: {k: v for k, v in s.items() if k not in {r['u'] for r in rs}}); raise
    print(f'{len(rs)} PRs posted to Slack')

def run(pr_rows, agents=False):
    now = datetime.datetime.now()
    if not connect.secret('slack'): return o.write('slack', setup(now))
    try:
        me, incoming, mine, complete = fetch(); rows = rows_of(me, incoming, mine)
        o.write('slack', build(rows, complete, now)); print(f'{len(rows)} Slack chats and mentions written')
        if agents and S.get('channel'): post(pr_rows)
    except connect.LoginError as x: o.write('slack', setup(now, str(x)))
