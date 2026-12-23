import os, time, json, tempfile, unittest
os.environ['GH_PR_OVERVIEW_CONFIG'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.example.json')
import pr_overview as o

def run(name, conclusion, at='2026-01-01'): return {'name': name, 'conclusion': conclusion, 'startedAt': at}

class Test(unittest.TestCase):
    def test_ci(self):
        self.assertEqual(o.ci_state([])[0], 'none')
        self.assertEqual(o.ci_state([run('a', 'SUCCESS')])[0], 'ok')
        self.assertEqual(o.ci_state([run('a', 'SUCCESS'), run('b', None)])[0], 'run')
        self.assertEqual(o.ci_state([run('a', 'FAILURE'), run('a', 'SUCCESS', '2026-01-02')])[0], 'ok')  # only the latest run counts
        self.assertEqual(o.ci_state([run('a', 'FAILURE'), run('b', None)])[0], 'red')

    def test_person(self):
        who = lambda repo, n=1, req=(), seen=(), files=(), last=None: o.person(repo, n, list(req), set(seen), list(files), last)
        self.assertEqual(who('monorepo', files=['src/billing/a.ts']), 'Hubert')
        self.assertEqual(who('monorepo', files=['apps/web/a.ts', 'apps/web/b.ts', 'src/billing/a.ts']), 'Mona')
        self.assertEqual(who('monorepo', files=['apps/website/a.ts']), 'Infra')  # a folder is not a name prefix
        self.assertEqual(who('monorepo', 12, files=['src/billing/a.ts']), 'Mona')
        self.assertEqual(who('website'), 'Mona')
        self.assertEqual(who('other', req=['Ann'], seen=['bob'], last='cy'), 'Ann')
        self.assertEqual(who('other', seen=['bob'], last='octocat'), 'Mona')
        self.assertEqual(who('other', seen=['bob']), 'bob')
        self.assertEqual(who('other'), 'No reviewer yet')

    def test_working_ends_with_a_push_or_after_four_hours(self):
        with tempfile.TemporaryDirectory() as d:
            o.WORK = os.path.join(d, 'w.json')
            self.assertIsNone(o.working('r', 1, 'aa'))
            with open(o.WORK, 'w') as f:
                json.dump({'r#1': {'sha': 'aa', 't': time.time(), 'what': 'x'}, 'r#2': {'sha': 'aa', 't': time.time() - 5 * 3600, 'what': 'x'}}, f)
            self.assertEqual([o.working('r', 1, 'aa'), o.working('r', 1, 'bb'), o.working('r', 2, 'aa')], ['x', None, None])

    def test_bots_are_not_people(self):
        u = lambda login, kind='User': {'login': login, '__typename': kind}
        self.assertEqual([o.human(u(x)) for x in ('octocat', 'talbot', 'our-review-bot', 'acme-pr-agent')], [True, True, False, False])
        self.assertTrue(o.isbot(u('renovate', 'Bot')))
        self.assertFalse(o.human(None))

    def test_titles_are_escaped(self):
        r = dict(repo='r', n=1, t='<script>x</script>', u='https://x', hum=[], hcr=[], bot='no', ci=('ok', 'Green'), conf=False, b='wait',
                 who='own', own=True, arch=False, note='', req=[], seen=False, draft=False, last='', days=0)
        self.assertNotIn('<script>x', o.build([r], o.datetime.datetime.now(), []))

    def test_autofix_starts_only_for_new_problems_from_trusted_people(self):
        import autofix as a
        o.ME = 'me'; user = lambda l: {'login': l, '__typename': 'User'}
        def pr(**x):
            p = dict(headRefOid='a' * 40, mergeable='MERGEABLE', reviewThreads={'nodes': []}, comments={'nodes': []}, reviews={'nodes': []}, commits={'nodes': []})
            return {**p, **x}
        c = lambda i, l, role: {'id': i, 'author': user(l), 'authorAssociation': role}
        self.assertEqual(a.problems(pr()), ({}, {}))
        self.assertEqual(list(a.problems(pr(mergeable='CONFLICTING'))[0]), ['conflict ' + 'a' * 12])
        said = a.problems(pr(comments={'nodes': [c('1', 'ann', 'MEMBER'), c('2', 'eve', 'NONE'), c('3', 'me', 'OWNER'), c('4', 'our-review-bot', 'NONE')]}))[1]
        self.assertEqual(list(said), ['1', '4'])
        thread = lambda done, who: {'isResolved': done, 'comments': {'nodes': [c('t', who, 'MEMBER')]}}
        self.assertEqual([len(a.problems(pr(reviewThreads={'nodes': [t]}))[0]) for t in (thread(False, 'ann'), thread(True, 'ann'), thread(False, 'me'))], [1, 0, 0])
        checks = lambda *cs: {'nodes': [{'commit': {'statusCheckRollup': {'contexts': {'pageInfo': {'hasNextPage': False}, 'nodes': list(cs)}}}}]}
        self.assertEqual(len(a.problems(pr(commits=checks(run('t', 'FAILURE'))))[0]), 1)
        self.assertEqual(len(a.problems(pr(commits=checks(run('t', 'FAILURE'), run('u', None))))[0]), 0)

    def test_only_changed_prs_are_loaded_again(self):
        import pr_overview as o
        p = lambda state, **k: {'mergeable': 'MERGEABLE', 'updatedAt': '1', 'commits': {'nodes': [{'commit': {'statusCheckRollup': state and {'state': state}}}]}, **k}
        for want, now, was, t in ((True, p('SUCCESS'), None, 0), (False, p('SUCCESS'), p('SUCCESS'), 900), (False, p(None), p(None), 900), (True, p('SUCCESS', updatedAt='2'), p('SUCCESS'), 900),
                                  (True, p('FAILURE'), p('SUCCESS'), 900), (True, p('SUCCESS'), p('SUCCESS'), 300), (False, p('PENDING'), p('PENDING'), 900), (True, p('PENDING'), p('PENDING'), 800),
                                  (True, p('SUCCESS', mergeable='UNKNOWN'), p('SUCCESS', mergeable='UNKNOWN'), 900)):
            self.assertEqual(o.stale(now, was and {'was': was, 't': t}, 1000), want)

    def test_a_killed_run_is_tried_again(self):
        import autofix as a, jira_overview as j
        e = {'seen': ['old', 'x'], 'new': ['x'], 'starts': [1]}
        self.assertEqual(a.unkilled({**e, 'pid': os.getpid()})['seen'], ['old'])  # the run is long gone
        for same in ({**e, 'pid': None}, {**e, 'pid': os.getpid(), 'starts': [time.time()]}): self.assertIs(a.unkilled(same), same)
        self.assertEqual([j.startable(ticket(), [], {'updated': '2026-01-01', 'starts': [1], 'pid': p}) for p in (os.getpid(), None)], [True, False])

    def test_agents_cannot_see_logins(self):
        import autofix as a, connect, shutil
        from unittest import mock
        if not shutil.which('bwrap'): self.skipTest('no bwrap')
        with tempfile.TemporaryDirectory() as d, mock.patch.object(o, 'CFG', d + '/c.json'), mock.patch.object(connect, 'SECRETS', d + '/secrets.json'), mock.patch('builtins.print'):
            connect.save('jira', {'token': 'x'}); self.assertEqual(os.stat(d + '/secrets.json').st_mode & 0o777, 0o600)
            with mock.patch.dict(a.A, command=['ls', '-A', d, os.path.expanduser('~/.ssh')]): out = a.agent('', '/', '/', 1)
            self.assertNotIn('secrets', out); self.assertNotIn('id_', out); self.assertNotIn('known_hosts', out)

    def test_review_must_end_with_pass(self):
        import autofix as a
        self.assertEqual([a.passed(x) for x in ('ok\nPASS', '**PASS**\n', 'PASS\nbut no', 'FAIL', '', 'It would PASS')], [True, True, False, False, False, False])

def ticket(key='WEB-1', status='To Do', kind='Task', updated='2026-01-01'):
    return {'key': key, 'fields': {'summary': 'Add <b>', 'status': {'name': status}, 'issuetype': {'name': kind}, 'updated': updated, 'project': {'name': 'Web'}, 'priority': None}}

class Jira(unittest.TestCase):
    def test_only_open_tickets_without_a_pr_start(self):
        import jira_overview as j
        go = lambda t, prs=(), e=None: j.startable(t, prs, e or {})
        self.assertTrue(go(ticket()))
        no = [go(ticket(status='Blocked')), go(ticket(kind='Epic')), go(ticket('WEB-9')), go(ticket('OPS-1')), go(ticket(), [1]), go(ticket(), e={'updated': '2026-01-01', 'starts': [1]}),
              go(ticket(updated='2'), e={'updated': '1', 'starts': [1, 1, 1]}), go(ticket(), e={'pid': os.getpid(), 'starts': [time.time()]})]
        self.assertEqual(no, [False] * len(no))
        self.assertTrue(go(ticket(), e={'pid': os.getpid(), 'starts': [1], 'updated': '0'}))  # the number of a long gone run
        self.assertEqual([go(ticket(), e={'updated': '2026-01-01', 'starts': [1], 'failed': time.time() - x}) for x in (60, 4000)], [False, True])
        self.assertTrue(go(ticket(updated='2'), e={'updated': '1', 'starts': [1], 'ask': 'which colour?'}))  # answered in Jira
        self.assertEqual([j.repo_of('WEB-7'), j.repo_of('WEB-8')], ['my-company/monorepo', 'my-company/website'])

    def test_key_in_title_or_branch(self):
        import jira_overview as j
        hit = lambda t, b='x': j.names('WEB-1', {'title': t, 'headRefName': b})
        self.assertEqual([hit('fix [WEB-1]'), hit('x', 'feat/WEB-1_Add'), hit('fix WEB-12'), hit('fix XWEB-1')], [True, True, False, False])

    def test_a_ticket_becomes_a_pr(self):
        import autofix as a, connect, jira_overview as j, subprocess
        from unittest import mock
        git = lambda *x, cwd: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', *x], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
        def run_with(answer, verdict='PASS'):
            with tempfile.TemporaryDirectory() as d:
                clone = os.path.join(d, 'clones', 'my-company', 'website'); os.makedirs(clone); origin = os.path.join(d, 'o.git')
                git('init', '-q', '--bare', origin, cwd=d); git('init', '-q', '-b', 'develop', cwd=clone); git('commit', '-q', '--allow-empty', '-m', 'a', cwd=clone)
                git('remote', 'add', 'origin', origin, cwd=clone); git('push', '-q', 'origin', 'develop', cwd=clone); made = []; real = a.sh
                def sh(*x, **k):
                    if x[0] != 'gh': return real(*x, **k)
                    made.append(x); return 'https://github.com/my-company/website/pull/5\n'
                def agent(prompt, tree, box, minutes):
                    if prompt.startswith('Review'): return verdict
                    self.assertIn('please add it', a.read(box, 'ticket.md'))
                    for f, t in answer.items():
                        with open(os.path.join(box, f), 'w') as h: h.write(t)
                    if 'title.txt' in answer: git('commit', '-q', '--allow-empty', '-m', 'b', cwd=tree)
                f = {'summary': 'Add it', 'description': 'please add it', 'issuetype': {'name': 'Task'}, 'comment': {'comments': []}}
                with mock.patch.multiple(o, DATA=d, gh=lambda *x: 'me'), mock.patch.multiple(a, sh=sh, agent=agent), mock.patch.multiple(j, STATE=d + '/s', PRS=d + '/p', branches=lambda *x: []), mock.patch.object(connect, 'jira', lambda *x, **k: {'fields': f}), mock.patch('builtins.print'):
                    j.work('WEB-1'); e = a.update(j.STATE, lambda s: s)['WEB-1']
                return e, made, git('branch', '--format=%(refname:short)', cwd=origin).split()
        done = {'title.txt': 'feat: add it', 'reply.md': 'Added.'}
        e, made, branches = run_with(done)
        self.assertEqual((e['url'][-1], e['ask'], branches), ('5', '', ['develop', 'feat/WEB-1_Add_it']))
        self.assertIn('--draft', made[0]); self.assertIn('feat: add it [WEB-1]', made[0])
        e, made, branches = run_with(done, 'FAIL')
        self.assertIn('review', e['ask']); self.assertEqual((made, branches), ([], ['develop']))
        e, made, branches = run_with({'question.md': 'Which colour?'})
        self.assertEqual((e['ask'], made, branches), ('Which colour?', [], ['develop']))

class Slack(unittest.TestCase):
    def m(self, ts, user, ch='D1', thread=None, text='hi'):
        return {'ts': str(ts), 'user': user, 'username': (user or 'app').lower(), 'text': text, 'permalink': 'https://x/p' + (f'?thread_ts={thread}' if thread else ''),
                'channel': {'id': ch, 'name': 'dev', 'is_im': ch[0] == 'D'}}

    def test_state(self):
        import slack_overview as s
        got = lambda inc, mine=(): [(r['b'], r['where'], r['note']) for r in s.rows_of('ME', inc, list(mine))]
        self.assertEqual(got([self.m(1, 'A'), self.m(2, 'A')]), [('open', 'Private chat', '2 messages since your last answer.')])
        self.assertEqual(got([self.m(1, 'A'), self.m(3, 'A')], [self.m(2, 'ME')])[0][2], 'Waiting for your answer.')
        self.assertEqual(got([self.m(1, 'A')], [self.m(2, 'ME')])[0][0], 'ok')
        self.assertEqual(got([self.m(1, 'A', 'C1')], [self.m(2, 'ME', 'C1', thread=1)])[0][0], 'ok')
        self.assertEqual(got([self.m(1, 'A', 'C1')], [self.m(2, 'ME', 'C1')])[0], ('open', '#dev', 'You wrote in the channel later, not in the thread.'))
        self.assertEqual([got([self.m(1, None)])[0][0], got([self.m(1, 'CALENDAR')]), got([self.m(1, 'ME')])], ['app', [], []])

    def test_text(self):
        import slack_overview as s
        self.assertEqual(s.clean('<@U1> <@U2|bo> <https://x|site> <!here> a &lt;b&gt;', {'U1': 'ann'}), '@ann @bo site !here a <b>')
        r = s.rows_of('ME', [self.m(1, 'A', text='<script>x</script> &lt;img&gt;')], [])
        self.assertNotIn('<img', s.build(r, True, o.datetime.datetime.now()))

    def test_each_pr_is_posted_once(self):
        import slack_overview as s
        r = dict(u='https://x/1', repo='web', n=1, t='a <!channel>', b='wait', ci=('ok', ''), own=False, arch=False, seen=False, hcr=[], who='Hubert')
        self.assertEqual([len(s.to_post([{**r, **x}], p)) for x, p in (({}, {}), ({}, {r['u']: 1}), ({'b': 'draft'}, {}), ({'seen': True}, {}), ({'ci': ('run', '')}, {}))], [1, 0, 0, 0, 0])
        t = s.message([r]); self.assertIn('<@U0123456789>', t); self.assertNotIn('<!channel>', t)

    def test_a_refused_post_is_tried_again_an_unclear_one_is_not(self):
        import connect, slack_overview as s
        from unittest import mock
        r = dict(u='https://x/1', repo='web', n=1, t='a', b='wait', ci=('ok', ''), own=False, arch=False, seen=False, hcr=[], who='Hubert')
        for err, left in ((connect.Refused, 0), (RuntimeError, 1)):
            with tempfile.TemporaryDirectory() as d, mock.patch.object(s, 'POSTED', d + '/p'), mock.patch.object(o, 'DATA', d), mock.patch.object(connect, 'slack', side_effect=err('no')):
                with self.assertRaises(err): s.post([r])
                self.assertEqual(len(s.a.update(s.POSTED, lambda x: x)), left)

if __name__ == '__main__': unittest.main()
