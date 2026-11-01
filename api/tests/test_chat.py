"""Web chat: tool specs, the streamed tool-calling loop, persistence."""
import importlib
import json

import httpx
import pytest
import respx

from src import chat, db

LLM = "http://llm.test/v1"


def _sse(chunks):
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "db_path", tmp_db)
    monkeypatch.setenv("FINANCE_DB_PATH", tmp_db)
    monkeypatch.setattr(chat, "LLM_BASE_URL", LLM)
    tools = chat.finance_tools()
    importlib.reload(tools)          # pick up FINANCE_DB_PATH
    from src.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _events(text):
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(l.split(": ", 1) for l in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_tool_specs_cover_every_tool_with_person():
    specs = chat.tool_specs()
    names = {s["function"]["name"] for s in specs}
    assert "finance_money_flow" in names and "finance_affordability_check" in names and len(specs) == 26
    assert "finance_goals_status" in names and "finance_event_costs" in names
    for s in specs:
        props = s["function"]["parameters"]["properties"]
        assert "person" in props and "books" in props
        assert props["books"]["enum"] == ["personal", "business"]
    spend = next(s for s in specs if s["function"]["name"] == "finance_spending_by_category")
    assert set(spend["function"]["parameters"]["required"]) == {"start", "end"}


def test_run_tool_reports_bad_input():
    assert "Unknown person" in chat.run_tool("finance_cashflow", '{"person": "Bob"}')["error"]
    assert "bad arguments" in chat.run_tool("finance_cashflow", "{nope")["error"]
    assert "unknown tool" in chat.run_tool("finance_rm_rf", "{}")["error"]


@respx.mock
async def test_chat_tool_loop_streams_and_persists(client, tmp_db):
    calls = []

    def reply(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:   # model asks for a tool
            return _sse([{"choices": [{"delta": {"reasoning_content": "hmm"}}]},
                         {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function":
                                      {"name": "finance_cashflow", "arguments": '{"months": 2,'}}]}}]},
                         {"choices": [{"delta": {"tool_calls": [{"index": 0, "function":
                                      {"arguments": ' "person": "User 2"}'}}]}}]}])
        return _sse([{"choices": [{"delta": {"content": "User 2 has "}}]},
                     {"choices": [{"delta": {"content": "no accounts yet."}}]}])

    respx.post(f"{LLM}/chat/completions").mock(side_effect=reply)
    r = await client.post("/chat", json={"message": "How is User 2 doing?", "asker_id": 2, "view_person_id": 2})
    ev = _events(r.text)
    kinds = [k for k, _ in ev]
    assert kinds == ["meta", "status", "tool", "delta", "delta", "done"]
    assert ev[2][1] == {"name": "cashflow", "args": {"months": 2, "person": "User 2"}}
    conv = ev[0][1]["conversation_id"]

    # the system prompt names who is asking; the tool result went back to the model
    assert "The person asking is User 2" in calls[0]["messages"][0]["content"]
    tool_msg = calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["person"] == "User 2"

    shown = (await client.get(f"/chat/conversations/{conv}")).json()
    assert [(m["role"], m["content"]) for m in shown["messages"]] == [
        ("user", "How is User 2 doing?"), ("assistant", "User 2 has no accounts yet.")]
    assert shown["messages"][1]["tools"] == ["cashflow"]

    # follow-up reuses history (user, assistant+tool_calls, tool, assistant)
    respx.post(f"{LLM}/chat/completions").mock(return_value=_sse([{"choices": [{"delta": {"content": "ok"}}]}]))
    await client.post("/chat", json={"message": "thanks", "conversation_id": conv})
    convs = (await client.get("/chat/conversations")).json()["conversations"]
    assert [c["title"] for c in convs] == ["How is User 2 doing?"]
    assert (await client.delete(f"/chat/conversations/{conv}")).status_code == 200
    assert (await client.post("/chat", json={"message": "x", "conversation_id": conv})).status_code == 404


@respx.mock
async def test_chat_reports_model_down(client):
    respx.post(f"{LLM}/chat/completions").mock(side_effect=httpx.ConnectError("refused"))
    ev = _events((await client.post("/chat", json={"message": "hi"})).text)
    assert ev[-1][0] == "error" and "Couldn't reach" in ev[-1][1]["message"]


def test_history_trims_at_user_boundary(tmp_db):
    conv = chat.create_conversation(tmp_db, None, "t")
    for i in range(40):
        chat.add_message(tmp_db, conv, {"role": "user", "content": f"q{i}"})
        chat.add_message(tmp_db, conv, {"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "finance_cashflow", "arguments": "{}"}}]})
        chat.add_message(tmp_db, conv, {"role": "tool", "tool_call_id": f"c{i}", "content": "{}"})
    hist = chat.load_history(tmp_db, conv)
    assert len(hist) <= chat.HISTORY_MESSAGES and hist[0]["role"] == "user"


def test_unfinished_tool_exchange_is_not_replayed(tmp_db):
    conv = chat.create_conversation(tmp_db, None, "t")
    chat.add_message(tmp_db, conv, {"role": "user", "content": "q1"})
    # e.g. an old/partial write: tool call with no result
    chat.add_message(tmp_db, conv, {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "finance_cashflow", "arguments": "{}"}}]})
    chat.add_message(tmp_db, conv, {"role": "user", "content": "q2"})
    hist = chat.load_history(tmp_db, conv)
    assert [m["role"] for m in hist] == ["user", "user"]


@respx.mock
async def test_disconnect_mid_tool_persists_nothing_partial(client, tmp_db):
    respx.post(f"{LLM}/chat/completions").mock(return_value=_sse([
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function":
                     {"name": "finance_cashflow", "arguments": "{}"}}]}}]}]))
    gen = chat.chat_stream(tmp_db, message="hi", conversation_id=None, asker_id=None, view_person_id=None)
    events = []
    async for ev in gen:
        events.append(ev)
        if ev.startswith("event: tool"):
            await gen.aclose()   # browser hit Stop
            break
    conv = json.loads(events[0].split("data: ")[1])["conversation_id"]
    with db.connect(tmp_db) as conn:
        roles = [r[0] for r in conn.execute("SELECT role FROM chat_messages WHERE conversation_id = ?", (conv,))]
    assert roles == ["user"]

@respx.mock
async def test_proposal_stream_and_model_content(client, tmp_db, monkeypatch):
    calls = []
    proposal = {'kind': 'merchant_rule', 'params': {'merchant': 'shop', 'category': 'FOOD_AND_DRINK'},
                'title': 'Set rule', 'impact': {'affected': 1},
                'before': [{'entity_type': 'merchant_category_rule', 'entity_id': 'shop', 'field': 'category', 'value': None}]}
    monkeypatch.setattr(chat, 'run_tool', lambda *args: {'proposal': proposal, 'note': 'private'})
    def reply(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return _sse([{'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 'p1', 'function': {'name': 'finance_propose_merchant_rule', 'arguments': '{}'}}]}}]}])
        return _sse([{'choices': [{'delta': {'content': 'Card ready.'}}]}])
    respx.post(f'{LLM}/chat/completions').mock(side_effect=reply)
    events = _events((await client.post('/chat', json={'message': 'fix it'})).text)
    card = next(v for k, v in events if k == 'proposal')
    content = json.loads(calls[1]['messages'][-1]['content'])
    assert content['proposal_id'] == card['id'] and 'params' not in content
    conv = events[0][1]['conversation_id']
    assert (await client.get(f'/chat/conversations/{conv}')).json()['proposals'][0]['tool_call_id'] == 'p1'
    result = await client.post(f"/proposals/{card['id']}/apply")
    assert result.status_code == 200
    assert (await client.post(f"/proposals/{card['id']}/apply")).status_code == 409
    with db.connect(tmp_db) as conn:
        row = conn.execute('SELECT actor, batch_id FROM change_log').fetchone()
        assert tuple(row) == ('agent', result.json()['batch_id'])
    assert (await client.post('/changes/' + result.json()['batch_id'] + '/undo')).status_code == 200
    assert (await client.get(f'/chat/conversations/{conv}')).json()['proposals'][0]['undone'] is True
    await client.delete(f'/chat/conversations/{conv}')
    with db.connect(tmp_db) as conn:
        assert conn.execute('SELECT count(*) FROM chat_proposals').fetchone()[0] == 0
