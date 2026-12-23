#!/usr/bin/env python3
"""Jira and Slack logins. They live in secrets.json next to the settings, readable only by you, and are never printed."""
import base64, getpass, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
import pr_overview as o

SECRETS = os.path.join(os.path.dirname(o.CFG), 'secrets.json')
SLACK_APP = 'https://api.slack.com/apps?new_app=1&manifest_json=' + urllib.parse.quote(json.dumps({
    'display_information': {'name': 'PR overview'}, 'oauth_config': {'scopes': {'user': ['search:read', 'chat:write']}}}))
JIRA_TOKEN = 'https://id.atlassian.com/manage-profile/security/api-tokens'
class LoginError(Exception): pass
class Refused(RuntimeError): """The service said no, so nothing happened there."""

class NoRedirect(urllib.request.HTTPRedirectHandler):  # a redirect would carry the token to another host
    def redirect_request(self, *a, **k): return None
OPEN = urllib.request.build_opener(NoRedirect)

def secret(name):
    try:
        with open(SECRETS, encoding='utf-8') as f: return json.load(f).get(name)
    except (OSError, ValueError): return None

def save(name, value):
    try:
        with open(SECRETS, encoding='utf-8') as f: old = json.load(f)
    except FileNotFoundError: old = {}
    os.makedirs(os.path.dirname(SECRETS), exist_ok=True)
    fd = os.open(SECRETS + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f: json.dump({**old, name: value}, f)
    os.replace(SECRETS + '.tmp', SECRETS)

def request(url, headers, data=None):
    body = json.dumps(data).encode() if data is not None else None
    if body: headers = {**headers, 'Content-Type': 'application/json; charset=utf-8'}
    for wait in (3, 10, 0):
        try:
            with OPEN.open(urllib.request.Request(url, body, headers), timeout=40) as r: return json.load(r)
        except urllib.error.HTTPError as x:
            if x.code == 401: raise LoginError('the login was refused')
            err = f'HTTP {x.code} {x.read()[:200].decode(errors="replace")}'
            if x.code == 429: wait = wait and min(int(x.headers.get('Retry-After') or wait), 60)
            elif x.code < 500: raise Refused(f'{urllib.parse.urlsplit(url).netloc} refused: {err}')
            elif body: break
        except OSError as x:
            err = str(x)
            if body: break  # the message may have arrived, sending it again could post it twice
        if not wait: break
        time.sleep(wait)
    raise RuntimeError(f'{urllib.parse.urlsplit(url).netloc} failed: {err}')

def jira(path, s=None, **q):
    s = s or secret('jira')
    auth = base64.b64encode(f'{s["email"]}:{s["token"]}'.encode()).decode()
    return request(f'{s["site"]}/rest/api/2/{path}' + ('?' + urllib.parse.urlencode(q) if q else ''), {'Authorization': 'Basic ' + auth, 'Accept': 'application/json'})

def slack(method, s=None, post=None, **q):
    s = s or secret('slack')
    r = request(f'https://slack.com/api/{method}' + ('?' + urllib.parse.urlencode(q) if q else ''), {'Authorization': 'Bearer ' + s['token']}, post)
    if not r.get('ok'):
        err = r.get('error', 'unknown error')
        if err in ('invalid_auth', 'not_authed', 'token_revoked', 'token_expired', 'account_inactive'): raise LoginError(f'the login was refused ({err})')
        raise Refused(f'Slack {method}: {err}' + (f' (needs {r["needed"]})' if r.get('needed') else ''))
    return r

def login(what):
    if what == 'jira':
        print(f'Create an API token here: {JIRA_TOKEN}')
        site = re.sub(r'^https://|/.*$', '', input('Jira address (like company.atlassian.net): ').strip())
        if not re.fullmatch(r'[\w-]+\.atlassian\.net', site): sys.exit('That is not an address like company.atlassian.net')
        s = {'site': 'https://' + site, 'email': input('Email of your Atlassian account: ').strip(), 'token': getpass.getpass('API token (stays invisible): ').strip()}
        name = jira('myself', s)['displayName']
    elif what == 'slack':
        print(f'1. Open this link, choose your workspace and create the app:\n{SLACK_APP}\n2. Click "Install to Workspace".\n3. Under "OAuth & Permissions" copy the "User OAuth Token" (xoxp-...).')
        s = {'token': getpass.getpass('User OAuth Token (stays invisible): ').strip()}
        if not s['token'].startswith('xoxp-'): sys.exit('A user token starts with xoxp-. A bot token cannot read your private messages.')
        a = slack('auth.test', s); s.update(user=a['user_id']); name = a['user']
    else: sys.exit('Usage: gh pr-overview login jira|slack')
    save(what, s); print(f'Connected as {name}. The {what.capitalize()} page fills within a minute.')

if __name__ == '__main__':
    try: login(sys.argv[1] if len(sys.argv) > 1 else '')
    except (LoginError, RuntimeError) as x: sys.exit(f'Not connected: {x}')
    except (KeyboardInterrupt, EOFError): sys.exit('\nStopped, nothing was saved.')
