# Cached replays (Stage 4d)

Three real pipeline runs, recorded with `python3 -m api.record_replays` (clean tree): Shanghai and Rotterdam on 4
Dec 2026 at commit **ae12595**, Suez re-recorded on 9 Dec 2026 at commit **2f0a649** (with the "wait at the canal"
option, OPEN_ITEMS B24; the 4 Dec Suez run had none), with the Groq LLM (openai/gpt-oss-20b) and static utilisation.
Each file holds the event, the stream messages, the full result, the recording date and commit, and the token use.

| File | Scenario | Groq tokens (in / out) | Response time |
|---|---|---|---|
| `shanghai_critical.json` | Port of Shanghai, critical, full closure | 3,812 / 971 | 3.45 s |
| `suez_critical.json` | Suez Canal, critical, full closure (9 Dec: 113 ships wait, 134 via the Cape) | 3,260 / 916 | 2.8 s |
| `rotterdam_high.json` | Port of Rotterdam, high, full closure | 3,718 / 924 | 2.56 s |

`POST /replays/{name}` sends the saved messages through the same stream with their recorded timing (each step capped
at 5 s) and needs no internet, Groq or PortWatch. The dashboard labels them "Replay of a run recorded on <date>".

Number check (`experiments/llm_number_check.py`, prompts rebuilt offline from the same event): the 9 Dec Suez
texts pass (0 numbers not from code, 0 mislabelled).

Note: the commit message of 99a9d31 names a wrong commit ("6a1e1f8"); the correct one is ae12595, as stored in
each file's `git_commit`.
