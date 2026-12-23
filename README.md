# gh-pr-overview

One page with all your open pull requests, across every repo: who reviewed them, bot approval, CI, merge conflicts and what is next. It also has a box per reviewer with the links nobody has reviewed yet, ready to copy.

It works for whoever is logged in to the GitHub command line tool. Everything runs on your computer, and the page stays there.

## Install

You need [`gh`](https://cli.github.com) (logged in with `gh auth login`) and Python 3.

```sh
gh extension install burgeralexander/gh-pr-overview
gh pr-overview start
```

`start` writes `PR-Overview.html` to your desktop and rebuilds it every 3 minutes while you are logged in. An open tab reloads itself.

| Command | Does |
|---|---|
| `gh pr-overview` | builds the page once |
| `gh pr-overview start` | builds it and keeps it up to date (Linux with systemd, macOS) |
| `gh pr-overview stop` | turns the automatic updates off |
| `gh pr-overview watch` | keeps it up to date while the command runs, for other systems |
| `gh extension upgrade pr-overview` | gets the newest version |

## Settings (optional)

No settings are needed: reviewers come from the review requests and past reviews. To change something, create `~/.config/gh-pr-overview/config.json` with any of these. [config.example.json](config.example.json) shows them all.

| Key | Meaning |
|---|---|
| `output` | where the page is written |
| `names` | names to show instead of GitHub logins |
| `review_bots` | review bots that run as normal user accounts. GitHub Apps and names ending in `-bot` or `-agent` are recognised. If set, "Approved and green" also needs a bot approval |
| `repo_reviewers` | who reviews a repo when nobody has been asked |
| `split_repo`, `areas`, `path_rules`, `default_area` | split one big repo by reviewer, using the changed file paths |
| `copy_as` | put one area's links into another person's copy box |
| `assign`, `notes` | reviewer or lasting note for a single PR, as `"repo#number"` |
| `merged_filter` | extra search terms for the "Merged" list, such as `org:my-company` |

To show a PR as "Being fixed now", add it to `~/.local/share/gh-pr-overview/working.json`:
`{"repo#12": {"sha": "<head commit>", "t": <unix time>, "what": "failing test"}}`. It ends with the next push, or after four hours.

## Test

```sh
python3 -m unittest
```
