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
        self.assertEqual(o.person('monorepo', 1, [], set(), ['src/billing/a.ts']), 'Hubert')
        self.assertEqual(o.person('monorepo', 1, [], set(), ['x']), 'Infra')
        self.assertEqual(o.person('monorepo', 12, [], set(), ['src/billing/a.ts']), 'Mona')
        self.assertEqual(o.person('website', 1, [], set(), []), 'Mona')
        self.assertEqual(o.person('other', 1, ['Ann'], {'bob'}, []), 'Ann')
        self.assertEqual(o.person('other', 1, [], {'octocat'}, []), 'Mona')
        self.assertEqual(o.person('other', 1, [], set(), []), 'No reviewer yet')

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
                 who='own', own=True, arch=False, note='', req=[], seen=False, draft=False)
        self.assertNotIn('<script>x', o.build([r], o.datetime.datetime.now(), []))

if __name__ == '__main__': unittest.main()
