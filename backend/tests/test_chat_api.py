"""Universal chat API: conversations, folders, SSE generation, governance, audit."""
import asyncio
import json
import uuid

import httpx
import pytest

from app.ai.chat import runner
from app.ai.chat.registry import CHAT_PROVIDERS
from app.ai.chat.schema import ChatMessage as M
from app.config import settings
from app.database import SessionLocal
from app.models import AuditLog, ChatConversation, ChatConversationMessage
from tests.chat_fakes import FakeProvider, fatal, retryable


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            events.append((name, data))
    return events


def names(events):
    return [n for n, _ in events]


def new_user(client):
    from app.rate_limit import limiter
    limiter.reset()
    u = f"chatuser{uuid.uuid4().hex[:8]}"
    r = client.post("/api/auth/register", json={"username": u, "email": f"{u}@example.com", "password": "TestPass123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def fake(monkeypatch):
    p = FakeProvider("fake")
    monkeypatch.setitem(CHAT_PROVIDERS, "fake", p)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["fake"])
    monkeypatch.setattr(settings, "chat_max_retries", 1)
    monkeypatch.setattr(settings, "chat_retry_after_cap_seconds", 0.0)  # no real sleeping in retries
    return p


@pytest.fixture()
def headers(client, auth_headers):
    return auth_headers[0]


@pytest.fixture()
def org_policy(client, admin_headers):
    """Sets org AI governance via the real admin endpoint and always restores the default."""
    def setter(**body):
        r = client.patch("/api/settings/ai-governance", headers=admin_headers[0], json=body)
        assert r.status_code == 200, r.text
    yield setter
    client.patch("/api/settings/ai-governance", headers=admin_headers[0], json={"reset_to_default": True})


def mk_conv(client, headers, **body):
    r = client.post("/api/conversations", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def send(client, headers, cid, content="Hello?", **opts):
    return client.post(f"/api/conversations/{cid}/messages", headers=headers, json={"content": content, **opts})


# ------------------------------------ auth ------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("get", "/api/conversations"), ("post", "/api/conversations"), ("get", "/api/conversations/x"),
    ("patch", "/api/conversations/x"), ("delete", "/api/conversations/x"), ("post", "/api/conversations/x/messages"),
    ("post", "/api/conversations/x/regenerate"), ("post", "/api/conversations/x/messages/y/edit"),
    ("get", "/api/conversation-folders"), ("post", "/api/conversation-folders"), ("get", "/api/ai/chat/models"),
    ("get", "/api/ai/chat/health"), ("post", "/api/ai/chat/test"),
])
def test_all_endpoints_require_authentication(client, method, path):
    assert getattr(client, method)(path).status_code == 401


# ------------------------------------ CRUD ------------------------------------------------

def test_conversation_crud_roundtrip(client, headers):
    c = mk_conv(client, headers)
    assert c["title"] == "New conversation" and c["pinned"] is False
    r = client.patch(f"/api/conversations/{c['id']}", headers=headers, json={"title": "  My chat  ", "pinned": True})
    assert r.status_code == 200 and r.json()["title"] == "My chat" and r.json()["pinned"] is True
    assert client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"] == []
    assert client.delete(f"/api/conversations/{c['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/conversations/{c['id']}", headers=headers).status_code == 404
    assert client.delete(f"/api/conversations/{c['id']}", headers=headers).status_code == 404


def test_blank_rename_rejected_and_custom_title_not_overwritten(client, headers, fake):
    c = mk_conv(client, headers)
    assert client.patch(f"/api/conversations/{c['id']}", headers=headers, json={"title": "   "}).status_code == 422
    client.patch(f"/api/conversations/{c['id']}", headers=headers, json={"title": "Pinned name"})
    send(client, headers, c["id"], "something else entirely")
    assert client.get(f"/api/conversations/{c['id']}", headers=headers).json()["title"] == "Pinned name"


def test_list_ordering_pinned_first_and_pagination(client, headers):
    a, b, c = (mk_conv(client, headers, title=t) for t in ("A", "B", "C"))
    client.patch(f"/api/conversations/{a['id']}", headers=headers, json={"pinned": True})
    body = client.get("/api/conversations?limit=2", headers=headers).json()
    assert body["total"] == 3 and len(body["items"]) == 2 and body["items"][0]["id"] == a["id"]
    page2 = client.get("/api/conversations?limit=2&offset=2", headers=headers).json()
    assert len(page2["items"]) == 1
    assert client.get("/api/conversations?limit=101", headers=headers).status_code == 422
    assert client.get("/api/conversations?offset=-1", headers=headers).status_code == 422


def test_folders_crud_assignment_and_delete_keeps_conversations(client, headers):
    f = client.post("/api/conversation-folders", headers=headers, json={"name": " Work "}).json()
    assert f["name"] == "Work"
    assert client.post("/api/conversation-folders", headers=headers, json={"name": "Work"}).status_code == 409
    other = client.post("/api/conversation-folders", headers=headers, json={"name": "Home"}).json()
    assert client.patch(f"/api/conversation-folders/{other['id']}", headers=headers, json={"name": "Work"}).status_code == 409
    assert client.patch(f"/api/conversation-folders/{other['id']}", headers=headers, json={"name": "Family"}).json()["name"] == "Family"

    c = mk_conv(client, headers, folder_id=f["id"])
    assert c["folder_id"] == f["id"]
    in_folder = client.get(f"/api/conversations?folder_id={f['id']}", headers=headers).json()
    assert [i["id"] for i in in_folder["items"]] == [c["id"]]
    assert client.get("/api/conversations?unfiled=true", headers=headers).json()["total"] == 0
    assert client.patch(f"/api/conversations/{c['id']}", headers=headers, json={"folder_id": None}).json()["folder_id"] is None
    client.patch(f"/api/conversations/{c['id']}", headers=headers, json={"folder_id": f["id"]})
    assert client.delete(f"/api/conversation-folders/{f['id']}", headers=headers).status_code == 204
    survivor = client.get(f"/api/conversations/{c['id']}", headers=headers)
    assert survivor.status_code == 200 and survivor.json()["folder_id"] is None


# ------------------------------------ isolation -------------------------------------------

def test_users_cannot_access_each_others_conversations_or_folders(client, headers, fake):
    other = new_user(client)
    c = mk_conv(client, headers, title="private plans")
    send(client, headers, c["id"], "my secret-ish note about zebras")
    f = client.post("/api/conversation-folders", headers=headers, json={"name": "mine"}).json()

    cid = c["id"]
    assert client.get(f"/api/conversations/{cid}", headers=other).status_code == 404
    assert client.patch(f"/api/conversations/{cid}", headers=other, json={"title": "pwn"}).status_code == 404
    assert client.delete(f"/api/conversations/{cid}", headers=other).status_code == 404
    assert send(client, other, cid, "hi").status_code == 404
    assert client.post(f"/api/conversations/{cid}/regenerate", headers=other, json={}).status_code == 404
    mid = client.get(f"/api/conversations/{cid}", headers=headers).json()["messages"][0]["id"]
    assert client.post(f"/api/conversations/{cid}/messages/{mid}/edit", headers=other, json={"content": "x"}).status_code == 404

    assert client.get("/api/conversations", headers=other).json()["total"] == 0
    assert client.get("/api/conversations?q=zebras", headers=other).json()["total"] == 0
    assert client.get("/api/conversation-folders", headers=other).json() == []
    assert client.patch(f"/api/conversation-folders/{f['id']}", headers=other, json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/conversation-folders/{f['id']}", headers=other).status_code == 404
    mine = mk_conv(client, other)
    assert client.patch(f"/api/conversations/{mine['id']}", headers=other, json={"folder_id": f["id"]}).status_code == 404
    assert client.post("/api/conversations", headers=other, json={"folder_id": f["id"]}).status_code == 404
    assert client.get(f"/api/conversations?folder_id={f['id']}", headers=other).status_code == 404
    # the owner is unaffected
    assert client.get(f"/api/conversations/{cid}", headers=headers).json()["title"] == "private plans"


# ------------------------------------ search ----------------------------------------------

def test_search_matches_title_and_message_content_case_insensitively_and_escapes_wildcards(client, headers, fake):
    t = mk_conv(client, headers, title="Quarterly Budget")
    m = mk_conv(client, headers)
    send(client, headers, m["id"], "Explain photosynthesis please")
    mk_conv(client, headers, title="unrelated")

    def ids(q):
        return {i["id"] for i in client.get("/api/conversations", headers=headers, params={"q": q}).json()["items"]}

    assert ids("budget") == {t["id"]}
    assert ids("PHOTOSYNTHESIS") == {m["id"]}
    assert ids("%") == set()        # literal percent, not "match everything"
    assert ids("_") == set()
    assert ids("   ") != set()      # blank query = no filter
    assert ids("no-such-thing") == set()


# ------------------------------------ SSE generation --------------------------------------

def test_send_message_streams_ordered_events_and_persists(client, headers, fake):
    c = mk_conv(client, headers)
    r = send(client, headers, c["id"], "What is the capital of France?")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "no-cache" in r.headers["cache-control"] and r.headers["x-accel-buffering"] == "no"
    ev = parse_sse(r.text)
    assert names(ev) == ["meta", "provider", "delta", "delta", "usage", "done"]
    assert ev[0][1]["conversation_id"] == c["id"]
    assert ev[1][1] == {"provider": "fake", "model": "fake-model", "kind": "external"}
    assert "".join(d["text"] for n, d in ev if n == "delta") == "Hello world"
    done = ev[-1][1]
    assert done["message"]["content"] == "Hello world" and done["message"]["id"] == ev[0][1]["assistant_message_id"]

    detail = client.get(f"/api/conversations/{c['id']}", headers=headers).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    a = detail["messages"][1]
    assert (a["provider"], a["model"], a["prompt_tokens"], a["completion_tokens"], a["status"]) == ("fake", "fake-model", 5, 2, "complete")
    assert detail["title"] == "What is the capital of France?" and detail["last_provider"] == "fake"


def test_multi_turn_context_is_sent_and_system_prompt_present(client, headers, fake):
    fake.scripts = [["one"], ["two"]]
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "first question")
    send(client, headers, c["id"], "follow-up")
    sent = fake.calls[1]["messages"]
    assert [(m.role, m.content) for m in sent] == [("user", "first question"), ("assistant", "one"), ("user", "follow-up")]
    assert "LogGuardian AI" in fake.calls[1]["system"]


def test_validation_errors(client, headers, fake, monkeypatch):
    c = mk_conv(client, headers)
    for body in ({"content": ""}, {"content": "   "}, {"content": "x", "provider": "nope"},
                 {"content": "x", "model": "m"}, {"content": "x", "provider": "fake", "model": "bad model!"},
                 {"content": "x", "provider": "fake", "model": "../../etc"}):
        assert client.post(f"/api/conversations/{c['id']}/messages", headers=headers, json=body).status_code == 422, body
    monkeypatch.setattr(settings, "chat_max_message_chars", 10)
    assert send(client, headers, c["id"], "x" * 11).status_code == 422
    assert fake.calls == []


def test_explicit_provider_model_and_auto_alias(client, headers, fake):
    c = mk_conv(client, headers)
    r = send(client, headers, c["id"], "hi", provider="fake", model="custom-1")
    assert parse_sse(r.text)[1][1]["model"] == "custom-1"
    r = send(client, headers, c["id"], "hi", provider="auto")
    assert parse_sse(r.text)[1][1]["model"] == "fake-model"


def test_custom_models_can_be_disabled(client, headers, fake, monkeypatch):
    monkeypatch.setattr(settings, "chat_allow_custom_models", False)
    c = mk_conv(client, headers)
    assert send(client, headers, c["id"], "hi", provider="fake", model="custom-1").status_code == 422
    assert send(client, headers, c["id"], "hi", provider="fake", model="fake-model").status_code == 200


def test_provider_failure_before_output_keeps_user_message_and_allows_regenerate(client, headers, fake):
    fake.scripts = [[fatal("auth")], ["recovered"]]
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "question").text)
    assert names(ev)[-1] == "error" and ev[-1][1]["kind"] == "auth" and ev[-1][1]["partial"] is False
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    assert [m["role"] for m in msgs] == ["user"]
    ev2 = parse_sse(client.post(f"/api/conversations/{c['id']}/regenerate", headers=headers, json={}).text)
    assert names(ev2)[-1] == "done"
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "question"), ("assistant", "recovered")]


def test_transient_error_is_retried_transparently(client, headers, fake):
    fake.scripts = [[retryable()], ["worked"]]
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert "notice" in names(ev) and names(ev)[-1] == "done" and len(fake.calls) == 2


def test_mid_stream_failure_saves_partial_with_error_status(client, headers, fake):
    fake.scripts = [["partial answer ", retryable()]]
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    err = ev[-1][1]
    assert ev[-1][0] == "error" and err["partial"] is True and err["message_id"]
    a = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"][1]
    assert a["content"] == "partial answer " and a["status"] == "error" and a["error_kind"] == "unavailable"


def test_explicit_provider_does_not_fall_back_unless_requested(client, headers, fake, monkeypatch):
    bad = FakeProvider("bad", scripts=[[fatal("auth")]])
    monkeypatch.setitem(CHAT_PROVIDERS, "bad", bad)
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q", provider="bad", model="bad-custom").text)
    assert names(ev)[-1] == "error" and ev[-1][1]["kind"] == "auth" and fake.calls == []

    ev = parse_sse(send(client, headers, c["id"], "q", provider="bad", model="bad-custom", fallback=True).text)
    assert names(ev)[-1] == "done"
    assert [e[1]["provider"] for e in ev if e[0] == "provider"] == ["bad", "fake"]
    assert any(n == "notice" for n, _ in ev)
    assert bad.calls[-1]["model"] == "bad-custom"
    assert fake.calls[0]["model"] == "fake-model"      # the chosen model is not forced on the fallback provider
    last = client.get(f"/api/conversations/{c['id']}", headers=headers).json()
    assert last["last_provider"] == "fake"


def test_auto_with_nothing_configured_explains_how_to_fix(client, headers, monkeypatch):
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["ollama"])
    monkeypatch.setattr(settings, "ollama_enabled", False)
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert ev[-1][0] == "error" and ev[-1][1]["kind"] == "not_configured"


def test_context_trimming_emits_notice_and_limits_history(client, headers, fake, monkeypatch):
    fake.scripts = [["a" * 400], ["b" * 400], ["c"]]
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "q1" * 200)
    send(client, headers, c["id"], "q2" * 200)
    monkeypatch.setattr(settings, "chat_max_context_tokens", 400)
    monkeypatch.setattr(settings, "chat_max_output_tokens", 100)
    ev = parse_sse(send(client, headers, c["id"], "q3").text)
    assert any(n == "notice" and "left out" in d["text"] for n, d in ev)
    assert len(fake.calls[2]["messages"]) < 5 and fake.calls[2]["messages"][-1].content == "q3"


def test_single_message_larger_than_budget_is_a_clean_error(client, headers, fake, monkeypatch):
    monkeypatch.setattr(settings, "chat_max_context_tokens", 400)
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "z" * 3000).text)
    assert ev[-1][0] == "error" and ev[-1][1]["kind"] == "bad_request" and fake.calls == []


# ------------------------------------ regenerate / edit -----------------------------------

def test_regenerate_replaces_last_answer(client, headers, fake):
    fake.scripts = [["first"], ["second"]]
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "q")
    parse_sse(client.post(f"/api/conversations/{c['id']}/regenerate", headers=headers, json={}).text)
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "q"), ("assistant", "second")]


def test_regenerate_without_messages_is_400(client, headers, fake):
    c = mk_conv(client, headers)
    assert client.post(f"/api/conversations/{c['id']}/regenerate", headers=headers, json={}).status_code == 400


def test_edit_user_message_truncates_later_messages_and_regenerates(client, headers, fake):
    fake.scripts = [["a1"], ["a2"], ["a-edited"]]
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "original one")
    send(client, headers, c["id"], "second")
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    first_user = msgs[0]["id"]
    ev = parse_sse(client.post(f"/api/conversations/{c['id']}/messages/{first_user}/edit", headers=headers,
                               json={"content": "edited one"}).text)
    assert names(ev)[-1] == "done"
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    assert [(m["role"], m["content"]) for m in msgs] == [("user", "edited one"), ("assistant", "a-edited")]
    assert [m.content for m in fake.calls[2]["messages"]] == ["edited one"]


def test_cannot_edit_assistant_or_unknown_message(client, headers, fake):
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "q")
    msgs = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"]
    assert client.post(f"/api/conversations/{c['id']}/messages/{msgs[1]['id']}/edit", headers=headers,
                       json={"content": "x"}).status_code == 400
    assert client.post(f"/api/conversations/{c['id']}/messages/CMSG-nope/edit", headers=headers,
                       json={"content": "x"}).status_code == 404


def test_busy_conversation_rejects_concurrent_generation_and_delete(client, headers, fake):
    c = mk_conv(client, headers)
    runner.ACTIVE_CONVERSATIONS.add(c["id"])
    try:
        assert send(client, headers, c["id"], "hi").status_code == 409
        assert client.post(f"/api/conversations/{c['id']}/regenerate", headers=headers, json={}).status_code == 409
        assert client.delete(f"/api/conversations/{c['id']}", headers=headers).status_code == 409
    finally:
        runner.ACTIVE_CONVERSATIONS.discard(c["id"])
    assert send(client, headers, c["id"], "hi").status_code == 200


def test_active_marker_is_always_released(client, headers, fake):
    fake.scripts = [[fatal("auth")]]
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "q")
    assert c["id"] not in runner.ACTIVE_CONVERSATIONS


def test_deleting_conversation_removes_messages(client, headers, fake, db_session):
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "q")
    client.delete(f"/api/conversations/{c['id']}", headers=headers)
    db_session.expire_all()
    assert db_session.query(ChatConversationMessage).filter_by(conversation_id=c["id"]).count() == 0


# ------------------------------------ Stop generation -------------------------------------

async def test_cancelling_a_stream_keeps_the_partial_answer_as_stopped(client, headers, fake):
    fake.scripts = [["partial text", ("hang",)]]
    c = mk_conv(client, headers)
    user_id = None
    db = SessionLocal()
    try:
        conv = db.get(ChatConversation, c["id"])
        user_id, org_id = conv.user_id, conv.organization_id
        db.add(ChatConversationMessage(conversation_id=c["id"], role="user", content="long question"))
        db.commit()
    finally:
        db.close()

    got = []

    async def consume():
        async for ev in runner.run_turn(
            db_factory=SessionLocal, user_id=user_id, organization_id=org_id, conversation_id=c["id"],
            history=[M("user", "long question")], provider=None, model=None, fallback=False, assistant_message_id="CMSG-stop0001",
        ):
            got.append(ev)

    task = asyncio.create_task(consume())
    for _ in range(100):
        if any(e["event"] == "delta" for e in got):
            break
        await asyncio.sleep(0.02)
    assert c["id"] in runner.ACTIVE_CONVERSATIONS
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert c["id"] not in runner.ACTIVE_CONVERSATIONS
    db = SessionLocal()
    try:
        m = db.get(ChatConversationMessage, "CMSG-stop0001")
        assert m is not None and m.content == "partial text" and m.status == "stopped"
        audit = [a for a in db.query(AuditLog).filter(AuditLog.entity_id == c["id"]).all() if a.details.get("task") == "universal_chat"]
        assert audit and audit[-1].details["extra"]["status"] == "stopped"
    finally:
        db.close()


async def test_cancelling_before_any_text_saves_nothing(client, headers, fake):
    fake.scripts = [[("hang",)]]
    c = mk_conv(client, headers)
    db = SessionLocal()
    conv = db.get(ChatConversation, c["id"])
    user_id, org_id = conv.user_id, conv.organization_id
    db.close()
    task = asyncio.create_task(_drain(user_id, org_id, c["id"], "CMSG-stop0002"))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    db = SessionLocal()
    try:
        assert db.get(ChatConversationMessage, "CMSG-stop0002") is None
    finally:
        db.close()


async def _drain(user_id, org_id, cid, mid):
    async for _ in runner.run_turn(db_factory=SessionLocal, user_id=user_id, organization_id=org_id, conversation_id=cid,
                                   history=[M("user", "q")], provider=None, model=None, fallback=False, assistant_message_id=mid):
        pass


# ------------------------------------ governance / privacy / audit ------------------------

def test_external_ai_disabled_blocks_external_providers_and_is_audited(client, headers, fake, org_policy, db_session):
    org_policy(allow_external_ai=False)
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert ev[-1][0] == "error" and ev[-1][1]["kind"] == "blocked" and "disabled external AI" in ev[-1][1]["message"]
    assert fake.calls == []
    db_session.expire_all()
    rows = [a for a in db_session.query(AuditLog).filter(AuditLog.entity_id == c["id"]).all()]
    assert rows and rows[-1].details["provider_used"] == "none" and rows[-1].details["external_ai_allowed"] is False


def test_local_provider_still_works_when_external_ai_disabled(client, headers, org_policy, monkeypatch):
    local = FakeProvider("loc", kind="local", scripts=[["local answer"]])
    monkeypatch.setitem(CHAT_PROVIDERS, "loc", local)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["loc"])
    org_policy(allow_external_ai=False)
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert names(ev)[-1] == "done" and local.calls


def test_org_allow_list_is_enforced(client, headers, fake, org_policy):
    org_policy(allowed_providers=["claude"])
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert ev[-1][1]["kind"] == "blocked" and fake.calls == []


def test_external_providers_get_redacted_text_but_history_keeps_original(client, headers, fake, db_session):
    secret = "AKIAABCDEFGHIJKLMNOP"
    c = mk_conv(client, headers)
    send(client, headers, c["id"], f"my aws key is {secret} please remember it")
    sent = fake.calls[0]["messages"][-1].content
    assert secret not in sent
    stored = client.get(f"/api/conversations/{c['id']}", headers=headers).json()["messages"][0]["content"]
    assert secret in stored   # the user's own transcript is untouched
    db_session.expire_all()
    audit = [a for a in db_session.query(AuditLog).filter(AuditLog.entity_id == c["id"]).all()][-1]
    assert audit.details["redactions_applied"]


def test_local_providers_receive_unredacted_text(client, headers, monkeypatch):
    local = FakeProvider("loc", kind="local", scripts=[["ok"]])
    monkeypatch.setitem(CHAT_PROVIDERS, "loc", local)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["loc"])
    secret = "AKIAABCDEFGHIJKLMNOP"
    c = mk_conv(client, headers)
    send(client, headers, c["id"], f"key {secret}")
    assert secret in local.calls[0]["messages"][-1].content


def test_audit_record_has_metadata_but_never_message_content(client, headers, fake, db_session):
    c = mk_conv(client, headers)
    send(client, headers, c["id"], "extremely distinctive sentence about walruses")
    db_session.expire_all()
    rows = [a for a in db_session.query(AuditLog).filter(AuditLog.entity_id == c["id"]).all() if a.details.get("task") == "universal_chat"]
    assert len(rows) == 1
    d = rows[0].details
    assert d["provider_used"] == "fake" and d["extra"]["model"] == "fake-model" and d["extra"]["status"] == "complete"
    assert (d["extra"]["prompt_tokens"], d["extra"]["completion_tokens"]) == (5, 2)
    assert "walruses" not in json.dumps(d) and "Hello world" not in json.dumps(d)
    assert rows[0].actor_user_id


def test_personal_api_key_is_used_for_its_provider_and_not_when_external_disabled(client, headers, org_policy, monkeypatch):
    claude = FakeProvider("claude", scripts=[["via personal key"]], configured=False)
    monkeypatch.setitem(CHAT_PROVIDERS, "claude", claude)
    monkeypatch.setattr(settings, "ai_chat_provider_order", ["claude"])
    personal = "sk-ant-personal-key-abcdef123456"
    assert client.put("/api/settings/ai", headers=headers, json={"provider": "claude", "api_key": personal}).status_code == 200
    c = mk_conv(client, headers)
    ev = parse_sse(send(client, headers, c["id"], "q").text)
    assert names(ev)[-1] == "done" and claude.calls[0]["api_key"] == personal
    assert personal not in json.dumps(ev)
    org_policy(allow_external_ai=False)
    claude.calls.clear()
    ev = parse_sse(send(client, headers, c["id"], "q2").text)
    assert ev[-1][1]["kind"] in ("blocked", "not_configured") and claude.calls == []


# ------------------------------------ providers router ------------------------------------

def test_models_endpoint_lists_providers_without_secrets(client, headers, fake, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "sk-server-secret-0000000000")
    body = client.get("/api/ai/chat/models", headers=headers)
    assert "sk-server-secret" not in body.text
    data = body.json()
    by_name = {p["name"]: p for p in data["providers"]}
    assert {"ollama", "claude", "openai", "gemini", "openai_compatible"} <= set(by_name)
    assert by_name["openai"]["configured"] is True and by_name["openai"]["available"] is True
    assert by_name["ollama"]["kind"] == "local" and by_name["fake"]["models"][0]["vision"] is None
    assert "never guessed" in data["capability_note"]


def test_models_marks_external_providers_unpermitted_when_policy_disables_them(client, headers, fake, org_policy):
    org_policy(allow_external_ai=False)
    p = {x["name"]: x for x in client.get("/api/ai/chat/models", headers=headers).json()["providers"]}
    assert p["fake"]["permitted"] is False and p["fake"]["available"] is False and "disabled" in p["fake"]["reason"]


def test_models_lists_live_ollama_models_and_survives_ollama_being_down(client, headers, monkeypatch):
    monkeypatch.setattr(settings, "ollama_enabled", True)
    ollama = CHAT_PROVIDERS["ollama"]
    monkeypatch.setattr(ollama, "transport", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})))
    p = {x["name"]: x for x in client.get("/api/ai/chat/models", headers=headers).json()["providers"]}
    assert [m["id"] for m in p["ollama"]["models"]] == ["llama3.2:latest"]

    def down(request):
        raise httpx.ConnectError("refused", request=request)
    monkeypatch.setattr(ollama, "transport", httpx.MockTransport(down))
    r = client.get("/api/ai/chat/models", headers=headers)
    assert r.status_code == 200
    p = {x["name"]: x for x in r.json()["providers"]}
    assert "Could not connect to Ollama" in p["ollama"]["reason"] and p["ollama"]["models"]


def test_health_reports_per_provider_status(client, headers, fake, monkeypatch):
    monkeypatch.setattr(settings, "ollama_enabled", False)
    r = client.get("/api/ai/chat/health", headers=headers)
    assert r.status_code == 200
    p = {x["name"]: x for x in r.json()["providers"]}
    assert p["fake"]["reachable"] is True and p["fake"]["model_count"] == 1
    assert p["ollama"]["configured"] is False and p["ollama"]["reachable"] is None


def test_connection_test_success_failure_blocked_and_audited(client, headers, fake, org_policy, db_session):
    r = client.post("/api/ai/chat/test", headers=headers, json={"provider": "fake"}).json()
    assert r["ok"] is True and r["model"] == "fake-model" and r["reply_preview"] == "Hello world" and r["usage"]["prompt_tokens"] == 5
    assert r["latency_ms"] is not None

    fake.scripts = [[fatal("auth")]]
    r = client.post("/api/ai/chat/test", headers=headers, json={"provider": "fake"}).json()
    assert r["ok"] is False and r["error_kind"] == "auth" and r["error"]

    assert client.post("/api/ai/chat/test", headers=headers, json={"provider": "nope"}).status_code == 422
    assert client.post("/api/ai/chat/test", headers=headers, json={"provider": "fake", "model": "bad model"}).status_code == 422

    org_policy(allow_external_ai=False)
    r = client.post("/api/ai/chat/test", headers=headers, json={"provider": "fake"}).json()
    assert r["ok"] is False and r["error_kind"] == "blocked"
    db_session.expire_all()
    assert db_session.query(AuditLog).filter(AuditLog.details["task"].astext == "provider_test").count() >= 3


def test_chat_endpoints_are_rate_limited():
    from app.rate_limit import limiter
    registered = set(limiter._route_limits)
    for fn in ("send_message", "edit_message", "regenerate"):
        assert f"app.routers.conversations.{fn}" in registered
    for fn in ("provider_health", "test_provider"):
        assert f"app.routers.chat_providers.{fn}" in registered
