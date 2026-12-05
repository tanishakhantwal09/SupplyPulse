# Cached replays (Stage 4d)

Three real pipeline runs, recorded with `python3 -m api.record_replays` on 4 Dec 2026 at commit **ae12595**
(clean tree), with the Groq LLM (openai/gpt-oss-20b) and static utilisation. Each file holds the event, the stream
messages, the full result, the recording date and commit, and the token use.

| File | Scenario | Groq tokens (in / out) | Response time |
|---|---|---|---|
| `shanghai_critical.json` | Port of Shanghai, critical, full closure | 3,812 / 971 | 3.45 s |
| `suez_critical.json` | Suez Canal, critical, full closure | 3,125 / 834 | 63.08 s (one 60 s wait after Groq's 8K tokens/minute limit) |
| `rotterdam_high.json` | Port of Rotterdam, high, full closure | 3,718 / 924 | 2.56 s |

`POST /replays/{name}` sends the saved messages through the same stream with their recorded timing (each step capped
at 5 s) and needs no internet, Groq or PortWatch. The dashboard labels them "Replay of a run recorded on <date>".

Note: the commit message of 99a9d31 names a wrong commit ("6a1e1f8"); the correct one is ae12595, as stored in
each file's `git_commit`.
