# The receiver of the first-screen events

The first screen (`/try`) counts five things: the first choice a visitor makes, a result they saw, another try, a
link they copied, and a link someone else opened and changed. The local app writes them to a file on the machine
it runs on and sends them nowhere (`GET /api/events`). The public copy on GitHub Pages has no program behind it,
so it needs somewhere to send them. This folder is that place: one Cloudflare Worker that writes each event as a
row of a Workers Analytics Engine dataset.

**State: written and tested on a laptop, not deployed.** Until it is deployed and the public copy is built with
its address, the public copy sends nothing. Nothing in this folder runs by itself.

## What is stored

One row per event, with these columns and nothing else:

| Column | Holds |
|---|---|
| `blob1` | name of the event: `first_choice`, `result_viewed`, `retry`, `share`, `relay_open`, `relay_change`, `resume`, `restart`, and from a local app only `task_start`, `task_stop`, `task_result`, `task_keep` |
| `blob2` | page (`try`) |
| `blob3` | `static` or `local` |
| `blob4`, `blob5`, `blob6` | challenge (for example `pinch-2-1`), version of the level, run on show |
| `blob7`, `blob8`, `blob9` | verdict on the page, what led to it, where the picture came from |
| `blob10` | a random number of the browser tab |
| `blob11` | a random number kept in the browser, so that two visits are not counted as two people |
| `blob12` | how a task ended (`goal_reached`, `candidates_tried`, `budget_reached`, `stopped`, ...); empty for every other event |
| `double1`, `double2` | radius of the circle in mm; 1 when the visit came from a copied link |

No address of the sender is read or stored, no cookie is set, and no text a person typed is in an event: a field
the Worker does not know is dropped. A visitor can turn the counting off on the page, and a browser that asks not
to be tracked sends nothing.

## Deploy it

Needs a Cloudflare account and Node.

```bash
cd CyberAgent/packaging/events-worker
npx wrangler login
npx wrangler deploy          # prints the address, for example https://cyberstudio-events.<account>.workers.dev
```

`ALLOWED_ORIGINS` in `wrangler.toml` names the pages that may send. Change it when the public copy moves to
another host.

Then build the public copy with that address. On GitHub: set the repository variable `CYBERSTUDIO_EVENTS_URL`
(Settings, Secrets and variables, Actions, Variables). The Pages workflow hands it to the build. By hand:

```bash
python3 packaging/pages.py --base /CyberStudio --events https://cyberstudio-events.<account>.workers.dev
```

A copy built without an address sends nothing and says so on the page.

## Read the counts

Analytics Engine is queried with SQL over HTTP (an API token with "Account Analytics: Read"):

```bash
curl "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/analytics_engine/sql" \
  -H "Authorization: Bearer $TOKEN" \
  -d "SELECT blob1 AS name, SUM(_sample_interval) AS events, COUNT(DISTINCT blob10) AS sessions
      FROM cyberstudio_events WHERE timestamp > NOW() - INTERVAL '7' DAY GROUP BY name ORDER BY events DESC"
```

The three rates of the first screen are counts of sessions (`blob10`): sessions with a `first_choice` out of all
sessions; sessions with a `retry` out of the sessions with a `result_viewed`; sessions with a `relay_change` out
of the sessions with a `relay_open`.

## Check it without deploying

```bash
python3 -m unittest discover -s tests -p 'test_events.py'    # from CyberAgent/
```

The test loads `worker.js` in Node, sends it requests and reads what it would have written. It does not prove
that Cloudflare accepts the configuration: that is only known after `wrangler deploy`.
