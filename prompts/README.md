# Prompts

Every LLM instruction used by the engine lives here as a versioned file:
`prompts/<name>/v<N>.md`. A prompt is never edited in place once released: create
`v<N+1>.md` and point the code at it. The version is recorded on every AI run and is
part of every cache key (CV version, job version, prompt version, model).

File format: a front-matter block followed by the system prompt text.

```
---
name: connection_check
version: 1
tier: fast            # fast | deep
purpose: one line
---
<system prompt>
```

CV text and any other candidate data are never placed in these files; they are sent
inside a delimited data block at run time (see `engine/.../llm/provider.py`).
