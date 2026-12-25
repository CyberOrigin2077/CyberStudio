---
summary: The events the first screen notes, the fields each may carry, and where they go.
note: What the first screen notes about a visit
nav: Events
kind: reference
source: CyberAgent/cyberstudio/events.py
---
# Events

The first screen notes what a visitor did, as a short list of named events. This is how the project can tell whether a visitor reached the verdict, changed it, and came back, without knowing who the visitor is.

> [!NOTE]
> An event is a name and a few values from fixed lists. It carries no text a visitor typed, no address and no account. In the local app it is written to a file in the home folder of this copy and sent nowhere. A static copy sends events only when it was built with an address to send them to.

<!-- generate: events -->

## Reading the counts

```bash
curl -s http://127.0.0.1:8791/api/events
```

answers with the count of each event and the rates worked out from them, from the file of this machine. The file is `events.jsonl` in the home folder: one JSON object per line, which you can read, copy or delete.

## Adding one

```bash
curl -s -X POST http://127.0.0.1:8791/api/events \
  -H 'Content-Type: application/json' -d '{"name": "result_viewed"}'
```

An event whose name is not in the list is refused. A field the code does not know is dropped. The surfaces that send events, and what each can and cannot count, are described under [The first screen](../modules/first-screen.md#what-is-counted).
