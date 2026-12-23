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

    def test_review_must_end_with_pass(self):
        import autofix as a
        self.assertEqual([a.passed(x) for x in ('ok\nPASS', '**PASS**\n', 'PASS\nbut no', 'FAIL', '', 'It would PASS')], [True, True, False, False, False, False])

if __name__ == '__main__': unittest.main()
