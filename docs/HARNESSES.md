# Adding a harness

A harness is any program that runs AI agents. realtalk ships with Claude Code, Codex and OpenCode. Adding another needs one file in
`~/.realtalk/harnesses/`, and nothing else: finding its agents, giving them work, new agents, model and effort, the inbox, voice, the Ctrl+A screen
and the live graph all work from that file.

## With a JSON file

For any program that takes a prompt and prints an answer:

```json
{
  "name": "mybot",
  "label": "My Bot",
  "run":    ["mybot", "ask", "--session", "{id}", "--model", "{model}", "--effort", "{effort}"],
  "resume": ["mybot", "ask", "--continue", "{id}", "--model", "{model}"],
  "models": ["fast", "deep"], "efforts": ["low", "high"], "model": "deep"
}
```

| Field | Meaning |
|---|---|
| `run` | starts one turn. The prompt goes to stdin, or wherever `{prompt}` is written |
| `resume` | continues agent `{id}`. Without it, `run` is used again |
| `{id}` `{model}` `{effort}` `{name}` `{folder}` | filled in per argument. An empty one is left out together with the flag before it |
| `answer` | if it prints JSON lines: where the answer is, like `result.text`. Otherwise everything it prints is the answer |
| `list` | optional: prints a JSON array of its agents. `fields` maps `id`, `name`, `folder`, `state`, `model` to its own keys |
| `send` | optional: hands `{text}` to the open agent `{id}` |

`state` is `working`, `idle`, `waiting` (it needs its user) or `resting` (closed, can be continued). No shell is ever involved.

## With Python

Subclass `realtalk.agents.base.Harness`. Two methods are needed, the rest have defaults:

```python
from realtalk.agents.base import Agent, Harness, Step

class MyBot(Harness):
    name, label, efforts = "mybot", "My Bot", ("low", "high")

    def installed(self): return True
    async def list(self): return [Agent("mybot", "42", "Night shift", state="idle", live=True)]
    async def start(self, prompt, folder, *, resume="", model="", effort="", name=""):
        yield Step("id", "42")            # as soon as it is known
        yield Step("step", "reading")     # anything worth showing live
        yield Step("done", "the answer")  # or Step("failed", "why")
```

Also `send(agent, text)` for open agents, `read(agent, last)` for its conversation, and `models()`. A file with the name of a built-in one replaces it.

## How a task travels

1. **An open agent** gets it as a message in its own conversation. Its answer is the last thing it says in the turn that message started, read from its
   conversation once it is quiet. It needs no special command.
2. **A closed or new agent** runs without a window, in a process of its own that keeps going if realtalk closes.
3. Either way the task is one numbered row in `~/.realtalk/mail.jsonl`, and the answer is read to the user when it comes, or the next time realtalk opens.

New agents work with the harness's own safe permissions (`auto` in Claude Code, `workspace-write` in Codex), never with permissions off.

# The live graph

`trace.py` has two calls, `flow(a, b, what)` and `state(node, …)`. Everything goes through a few doorways that already make them: the model's socket, tools,
quick tools, programs, the Mac helper, files, agents, listeners. A new tool, file, agent or harness is therefore in the graph from its first use. To say
more when a node is clicked, add a function for its group to `trace.describers`.
