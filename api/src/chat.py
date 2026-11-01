"""Web chat with the local finance agent (Qwen via llama-swap).

Same prompt, notes and read-only tools as the opencode `finance` agent: the
tool functions are imported from ../mcp/finance_mcp/tools.py and run
in-process. Answers stream to the browser as server-sent events:

  meta {conversation_id}  ·  status {text}  ·  tool {name, args}
  proposal {id, kind, title, impact, status, tool_call_id}  ·  delta {text}  ·  done {}  ·  error {message}
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import sys
import typing
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
import pydantic

from . import db

logger = logging.getLogger("finance-quest.chat")

MCP_DIR = Path(os.environ.get("FINANCE_MCP_DIR", Path(__file__).resolve().parents[2] / "mcp"))
# Rule matching and health are imported directly by several endpoints, so the
# shared package must be importable from startup, not only after chat loads it.
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:9080/v1").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.8-27b")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "dummy")
LLM_TEMPERATURE = float(os.environ.get("LLM_TEMPERATURE", "0.3"))
MAX_TOOL_ROUNDS = 8
HISTORY_MESSAGES = 60      # earlier turns are dropped (at a user-message boundary)
TOOL_PREFIX = "finance_"   # matches the names opencode shows the model

_tools_mod = None


def finance_tools():
    """The shared tool module, imported lazily so the dashboard works even if
    the MCP directory isn't mounted (chat then reports itself unavailable)."""
    global _tools_mod
    if _tools_mod is None:
        if str(MCP_DIR) not in sys.path:
            sys.path.insert(0, str(MCP_DIR))
        from finance_mcp import tools  # type: ignore[import-not-found]
        _tools_mod = tools
    return _tools_mod


def tool_specs() -> list[dict[str, Any]]:
    """OpenAI-style function specs generated from the tool signatures."""
    specs = []
    for fn in finance_tools().TOOLS:
        hints = typing.get_type_hints(fn)
        fields = {
            name: (hints[name], ... if p.default is inspect.Parameter.empty else p.default)
            for name, p in inspect.signature(fn).parameters.items()
        }
        schema = pydantic.create_model(fn.__name__, **fields).model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        specs.append({"type": "function", "function": {
            "name": TOOL_PREFIX + fn.__name__,
            "description": inspect.cleandoc(fn.__doc__ or ""),
            "parameters": schema,
        }})
    return specs


def run_tool(name: str, raw_args: str) -> dict[str, Any]:
    fns = {TOOL_PREFIX + f.__name__: f for f in finance_tools().TOOLS}
    fn = fns.get(name) or fns.get(TOOL_PREFIX + name)
    if fn is None:
        return {"error": f"unknown tool {name}"}
    try:
        args = json.loads(raw_args or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be a JSON object")
    except ValueError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    try:
        return fn(**args)
    except (TypeError, ValueError) as e:
        return {"error": str(e)}
    except Exception as e:  # a tool bug shouldn't kill the conversation
        logger.exception("tool %s failed", name)
        return {"error": f"{name} failed: {e}"}


def system_prompt(asker: str | None, viewing: str) -> str:
    prompt = (MCP_DIR / "agent-prompt.md").read_text().strip()
    notes = finance_tools().CFG.notes()
    parts = [prompt]
    if notes:
        parts.append("Facts the household has confirmed about their finances (always apply these; "
                     "they override your own assumptions):\n" + notes)
    who = (f"The person asking is {asker}." if asker
           else "The person asking hasn't said who they are; if they say I/my/me, ask whether they are User 1 or User 2.")
    parts.append(f"Today is {db.local_today().isoformat()}. This chat is in the Finance Quest web app. {who} "
                 f"They are currently looking at the {viewing} view. Format answers in Markdown; "
                 "use short tables for lists of numbers.")
    return "\n\n".join(parts)


# ---------- storage ----------

def create_conversation(db_path: str, asker_id: int | None, title: str) -> int:
    now = db.utcnow()
    with db.connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO chat_conversations (person_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (asker_id, title[:80] or "New chat", now, now))
        conn.commit()
        return int(cur.lastrowid)


def add_message(db_path: str, conv_id: int, *msgs: dict[str, Any]) -> None:
    """Persist messages in one transaction — an assistant tool-call turn is
    always stored together with all of its tool results."""
    now = db.utcnow()
    with db.connect(db_path) as conn:
        conn.executemany(
            """INSERT INTO chat_messages (conversation_id, role, content, tool_calls, tool_call_id, name, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [(conv_id, m["role"], m.get("content"),
              json.dumps(m["tool_calls"]) if m.get("tool_calls") else None,
              m.get("tool_call_id"), m.get("name"), now) for m in msgs])
        conn.execute("UPDATE chat_conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
        conn.commit()


def load_history(db_path: str, conv_id: int) -> list[dict[str, Any]]:
    with db.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT role, content, tool_calls, tool_call_id, name FROM chat_messages "
            "WHERE conversation_id = ? ORDER BY id", (conv_id,)).fetchall()
    msgs = []
    for r in rows:
        m: dict[str, Any] = {"role": r["role"], "content": r["content"] or ""}
        if r["tool_calls"]:
            m["tool_calls"] = json.loads(r["tool_calls"])
        if r["tool_call_id"]:
            m["tool_call_id"] = r["tool_call_id"]
        msgs.append(m)
    msgs = _complete_exchanges(msgs)
    if len(msgs) > HISTORY_MESSAGES:
        cut = len(msgs) - HISTORY_MESSAGES
        # never start mid tool-exchange: begin at the next user message
        while cut < len(msgs) and msgs[cut]["role"] != "user":
            cut += 1
        msgs = msgs[cut:]
    return msgs


def _complete_exchanges(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop any assistant tool-call turn whose results aren't all present (and
    orphaned tool results), so a replayed history is always valid."""
    answered = {m.get("tool_call_id") for m in msgs if m["role"] == "tool"}
    keep_calls: set[str] = set()
    out = []
    for m in msgs:
        if m["role"] == "assistant" and m.get("tool_calls"):
            ids = {c["id"] for c in m["tool_calls"]}
            if not ids <= answered:
                continue
            keep_calls |= ids
        elif m["role"] == "tool" and m.get("tool_call_id") not in keep_calls:
            continue
        out.append(m)
    return out


def conversation_exists(db_path: str, conv_id: int) -> bool:
    with db.connect(db_path) as conn:
        return conn.execute("SELECT 1 FROM chat_conversations WHERE id = ?", (conv_id,)).fetchone() is not None


# ---------- the agent loop ----------

def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _complete(client: httpx.AsyncClient, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
                    ) -> AsyncIterator[tuple[str, Any]]:
    """One streamed completion. Yields ("content", text) / ("reasoning", text)
    as they arrive, then ("final", {"content", "tool_calls"})."""
    body = {"model": LLM_MODEL, "messages": messages, "tools": tools, "stream": True,
            "temperature": LLM_TEMPERATURE}
    content, calls = [], {}
    async with client.stream("POST", f"{LLM_BASE_URL}/chat/completions", json=body,
                             headers={"Authorization": f"Bearer {LLM_API_KEY}"}) as r:
        if r.status_code != 200:
            text = (await r.aread()).decode(errors="replace")[:300]
            raise RuntimeError(f"model server returned {r.status_code}: {text}")
        async for line in r.aiter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    yield "reasoning", delta["reasoning_content"]
                if delta.get("content"):
                    content.append(delta["content"])
                    yield "content", delta["content"]
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", 0), {"id": None, "name": "", "arguments": ""})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
    tool_calls = [
        {"id": c["id"] or f"call_{i}", "type": "function",
         "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
        for i, c in sorted(calls.items()) if c["name"]
    ]
    yield "final", {"content": "".join(content), "tool_calls": tool_calls}


async def chat_stream(db_path: str, *, message: str, conversation_id: int | None,
                      asker_id: int | None, view_person_id: int | None, books: str = "personal") -> AsyncIterator[str]:
    try:
        tools = tool_specs()
    except Exception as e:
        logger.exception("finance tools unavailable")
        yield _sse("error", {"message": f"The finance agent's tools aren't available on the server ({e})."})
        return

    people = {p["id"]: p["name"] for p in db.get_people(db_path)}
    asker = people.get(asker_id) if asker_id else None
    viewing = people.get(view_person_id, "Together (both people)") if view_person_id else "Together (both people)"

    if conversation_id is None:
        conversation_id = create_conversation(db_path, asker_id, message.strip().splitlines()[0])
    yield _sse("meta", {"conversation_id": conversation_id})

    history = load_history(db_path, conversation_id)
    user_msg = {"role": "user", "content": message}
    add_message(db_path, conversation_id, user_msg)
    if books == "business":
        viewing = "Business (one shared business; use books=business; ignore person for business tools)"
    messages = [{"role": "system", "content": system_prompt(asker, viewing)}, *history, user_msg]

    timeout = httpx.Timeout(connect=10, read=600, write=30, pool=600)  # one model slot: requests queue
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(MAX_TOOL_ROUNDS):
            final = None
            thinking_sent = False
            try:
                async for kind, value in _complete(client, messages, tools):
                    if kind == "content":
                        yield _sse("delta", {"text": value})
                    elif kind == "reasoning" and not thinking_sent:
                        thinking_sent = True
                        yield _sse("status", {"text": "Thinking…"})
                    elif kind == "final":
                        final = value
            except (httpx.HTTPError, RuntimeError) as e:
                logger.warning("model call failed: %s", e)
                yield _sse("error", {"message": f"Couldn't reach the finance model: {e}"})
                return
            assert final is not None
            assistant = {"role": "assistant", "content": final["content"]}
            if not final["tool_calls"]:
                add_message(db_path, conversation_id, assistant)
                yield _sse("done", {})
                return
            assistant["tool_calls"] = final["tool_calls"]
            results = []
            for call in final["tool_calls"]:
                name, raw = call["function"]["name"], call["function"]["arguments"]
                try:
                    shown = json.loads(raw or "{}")
                except ValueError:
                    shown = raw
                yield _sse("tool", {"name": name.removeprefix(TOOL_PREFIX), "args": shown})
                result = await asyncio.to_thread(run_tool, name, raw)
                if isinstance(result, dict) and "proposal" in result:
                    p = result["proposal"]
                    now = db.utcnow()
                    with db.connect(db_path) as conn:
                        cur = conn.execute("INSERT INTO chat_proposals (conversation_id, tool_call_id, kind, params, title, impact, before, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                                           (conversation_id, call["id"], p["kind"], json.dumps(p["params"]), p["title"], json.dumps(p["impact"]), json.dumps(p["before"]), now, now))
                        proposal_id = cur.lastrowid
                        conn.commit()
                    yield _sse("proposal", {"id": proposal_id, "kind": p["kind"], "title": p["title"], "impact": p["impact"], "status": "pending", "tool_call_id": call["id"]})
                    result = {"proposal_id": proposal_id, "status": "pending", "title": p["title"], "impact": p["impact"], "note": "Shown to the user as a card with Apply/Dismiss. Not applied yet; do not say it was changed."}
                results.append({"role": "tool", "tool_call_id": call["id"],
                                "content": json.dumps(result, default=str)})
            # Stored only once every call has a result: a client that disconnects
            # mid-tool leaves no half-finished exchange behind.
            add_message(db_path, conversation_id, assistant, *results)
            messages += [assistant, *results]
        yield _sse("error", {"message": "The agent used too many tool calls without answering; try rephrasing."})
