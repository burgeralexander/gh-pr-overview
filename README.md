# gh-pr-overview

One page with all your open pull requests, across every repo: who reviewed them, bot approval, CI, merge conflicts and what is next. It also has a box per reviewer with the links nobody has reviewed yet, ready to copy.

Two more pages are one click away: **Jira** (your open tickets, their state and their pull requests) and **Slack** (private messages and mentions, and whether you answered).

It works for whoever is logged in to the GitHub command line tool. Everything runs on your computer, and the page stays there. If you want, it also starts an agent for every failed check, conflict or new review comment, and one for every Jira ticket.

## Install

You need [`gh`](https://cli.github.com) (logged in with `gh auth login`) and Python 3.

```sh
gh extension install burgeralexander/gh-pr-overview
gh pr-overview start
```

`start` writes `PR-Overview.html` to your desktop and rebuilds it every minute while you are logged in. An open tab reloads itself.

| Command | Does |
|---|---|
| `gh pr-overview` | builds the page once |
| `gh pr-overview start` | builds it and keeps it up to date (Linux with systemd, macOS) |
| `gh pr-overview stop` | turns the automatic updates off |
| `gh pr-overview watch` | keeps it up to date while the command runs, for other systems |
| `gh pr-overview settings` | opens your settings |
| `gh pr-overview login jira` | connects Jira |
| `gh pr-overview login slack` | connects Slack |
| `gh extension upgrade pr-overview` | gets the newest version |

## Settings (optional)

No settings are needed. `gh pr-overview settings` opens `~/.config/gh-pr-overview/config.json`, and [config.example.json](config.example.json) shows every setting. A change shows up within a minute.

**Who should review**

| Key | Meaning |
|---|---|
| `suggest_by` | where the reviewer comes from, first match wins. Default: `["requested", "folders", "last_touched", "repo", "reviewed"]` |
| `folders` | folder or file to person: `{"repo/apps/web": "ann", "repo/*billing*": "bob"}`. The longest match decides for each file, the person with most files wins |
| `repo_reviewers` | person for a whole repo |
| `assign` | person for a single PR, as `"repo#number"` |

`requested` is who was asked for a review, `last_touched` who last changed the PR's biggest files on the base branch, and `reviewed` who reviewed it before.

**What the page shows**

| Key | Meaning |
|---|---|
| `output` | where the page is written |
| `names` | names to show instead of GitHub logins |
| `hide_repos` | repos to leave out, such as `"my-company/archive-*"` |
| `waiting_days` | mark PRs that nobody has reviewed for this many days (7) |
| `copy_message` | text for the copy boxes, with `{name}` and `{links}` |
| `notes` | a lasting note for a PR |
| `split_repo`, `areas`, `default_area`, `copy_as` | split one big repo by person, name each area, and choose who gets the rest |
| `review_bots` | review bots that run as normal user accounts. GitHub Apps and names ending in `-bot` or `-agent` are recognised. If set, "Approved and green" also needs a bot approval |
| `merged_filter` | extra search terms for the "Merged" list, such as `org:my-company` |

## Agents that fix your PRs (off by default)

```json
"auto_fix": {"repos": ["my-company/*"], "skip": ["my-company/infrastructure"], "max_parallel": 2, "max_per_day": 3}
```

Every minute, each new failed commit, merge conflict, open review thread, comment or review on your PRs in these repos starts one agent. It needs [Claude Code](https://claude.com/claude-code) and uses your plan. The page shows the PR as "Being fixed now", and the result as a note.

1. The agent works in its own copy of the branch, without a GitHub login.
2. A second agent reviews the complete diff.
3. Only if that passes and nobody pushed in the meantime, the change is pushed and a comment is posted **in your name**.

It never merges, approves, force-pushes or resolves threads. Only comments by members and collaborators of the repo and by your `review_bots` count, because a comment becomes part of the agent's task. The agent can still run commands on your computer as you, so only list repos whose code you trust. On Linux with [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`), it cannot see your GitHub, Jira, Slack, SSH and cloud logins. On macOS nothing hides them.

| Key | Meaning |
|---|---|
| `max_parallel`, `max_per_day`, `minutes` | agents at once (2), starts per PR and day (3), time limit (90) |
| `max_load` | start nothing while the computer is busier than this |
| `instructions` | extra rules, per repo or for all with `"*"` |
| `hide_paths` | more files or folders in your home to hide from agents (needs `bwrap`) |
| `command` | a different agent command that reads its task from standard input |

Logs are in `~/.local/share/gh-pr-overview/logs`.

To show a PR as "Being fixed now", add it to `~/.local/share/gh-pr-overview/working.json`:
`{"repo#12": {"sha": "<head commit>", "t": <unix time>, "what": "failing test"}}`. It ends with the next push, or after four hours.

## Jira

`gh pr-overview login jira` asks for your Jira Cloud address, email and an [API token](https://id.atlassian.com/manage-profile/security/api-tokens). Jira is only read, never changed.

```json
"jira": {"agents": true, "repos": {"WEB": "my-company/website"}}
```

With `agents` on, every open ticket of yours in these projects that has no pull request yet gets an agent. A PR by anybody counts if the ticket key is in its title or branch name. The agent works as described above: own copy, no GitHub login, a second agent reviews. Comments by service desk customers are left out. Then the branch is pushed and a **draft** PR is opened in your name. If the ticket is unclear or needs a decision, nothing is pushed, the page shows the question, and an agent tries again once the ticket changes. After an error it tries again an hour later. If `auto_fix` covers the repo, these drafts get fixes too.

| Key | Meaning |
|---|---|
| `repos` | Jira project, or a single ticket, to repo |
| `base` | target branch per repo, if not the default branch |
| `jql` | which tickets the page shows. Default: open tickets assigned to you |
| `skip`, `skip_statuses`, `skip_types` | tickets no agent should start on. `skip_types` is `["Epic"]` by default |
| `draft` | `false` opens the PR ready for review |
| `max_parallel`, `max_per_day`, `max_tries`, `minutes` | agents at once (1), starts per day (5), tries per ticket (3), time limit (120) |

`instructions`, `command` and `max_load` come from `auto_fix`.

## Slack

`gh pr-overview login slack` prints a link that creates a small Slack app of your own with two permissions: `search:read` and `chat:write`. Your workspace may ask an admin to approve it.

A private chat is "Answered" once you wrote after its newest message, a mention once you answered in its thread. "Done" on the page marks a message as dealt with, in this browser only.

```json
"slack": {"channel": "C0123456789", "people": {"Ann": "U0123456789"}}
```

With `channel` set, each PR that is green, has no conflict and was never reviewed by a person is posted there once, **in your name**, grouped by suggested reviewer. `people` turns a reviewer's name into a mention. `message` changes the first line, `days` how far back the page looks (14), and `hide_from` leaves out senders.

The logins are in `~/.config/gh-pr-overview/secrets.json`, and the pages contain your messages. Both are readable only by your user.

## Test

```sh
python3 -m unittest
```
