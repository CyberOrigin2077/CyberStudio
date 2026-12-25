---
summary: The one format a skill is shipped in, shared by teacher production, training, replay and the workspace.
note: The one format a skill is shipped in
nav: Skill packages
kind: guide
source: docs/SKILL_PACKAGE.md
---
# Skill packages

A skill is a folder with a manifest. The same folder is read by the hub that lists it, the body that installs it, the practice that runs it, the replay that draws its teacher reference, and the certificate that names its author. Nine packages ship, and all of them validate.

```bash
cyberstudio skill list                 # the packages in the hub, with the evidence each can back
cyberstudio skill info cut-tape        # one package: stages, author, version, references
cyberstudio skill validate             # check every package against the format
```

<!-- include: docs/SKILL_PACKAGE.md noheading -->

## In the package

| Where | What |
|---|---|
| [`cyberstudio.skillpack`](../reference/python/cyberstudio.skillpack.md) | Reads, validates and fingerprints skill packages |
| `cyberstudio/hub/` | The registry and the nine packages |
| [`cyberstudio.workspace`](../reference/python/cyberstudio.workspace.md) | Installs a package into a body |

Tools: [`list_cyberhub_skills`](../reference/mcp.md#list_cyberhub_skills) and [`install_skill`](../reference/mcp.md#install_skill).
