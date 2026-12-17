---
description: "Bring the local full-text index in line with the vault and say how many notes and Episodes it added, changed or removed."
disable-model-invocation: true
---

# Reindex

Make the local search index agree with the vault as it is now. Run this after a bulk move or import, or when search seems to miss notes that exist. The command writes no note and changes nothing in the vault; it only updates the index file kept outside the vault.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root.

## The run

This command needs a shell; with only the `obsidian_*` MCP tools, say so and stop.

One command does the whole refresh. It turns the index switch on for this process and removes any time budget, so the refresh runs to the end rather than stopping early:

```text
uv run --directory "SKILL_ROOT" python -c "import json,os,sys; os.environ['MERIDIAN_MEM_INDEX']='1'; [os.environ.pop(k,None) for k in ('MERIDIAN_MEM_REFRESH_BUDGET_S','CEREBRO_REFRESH_BUDGET_S')]; sys.path[:0]=[os.path.join(sys.argv[1],'scripts'),os.path.join(sys.argv[1],'integrations','obsidian-mcp-server')]; import meridian_index as ci; v=sys.argv[2]; c=ci.refresh(v); print(json.dumps({'refresh':c,'notes':ci.doc_count(v,'note'),'episodes':ci.doc_count(v,'episode')}))" "SKILL_ROOT" "VAULT"
```

## What a finished run leaves

The index matches the vault. The owner has the numbers from the refresh (`added`, `changed`, `removed`, and `left` if the key is present) and the index's totals: notes, and `episode` rows, which are the word-for-word session records under `Sources/Episodes`.

## Rules

Report the numbers as they came back and say what they mean in a sentence: a first run adds everything, a later run should add and change only what moved, and a second run straight after the first should add nothing. If `left` is above zero, the refresh did not finish; say so and offer to run it again.

When the command fails, stop and show the error exactly as printed. Do not retry with other settings, delete the index, or edit any note to get around it. Typical causes are a vault path that does not exist or an index folder that cannot be written; report which one the error points at.

Never add a log line for this command: it writes nothing to the vault.
