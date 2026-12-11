"""Phase 17E: services/ai_context.py, services/ai_consultant.py and the AI consultant API.
Gemini is always mocked: no test calls the real API."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import pytest
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.workspaces.models import AIConversation, AuditLog, BusinessAlert, WorkspaceMembership
from services import ai_consultant, ai_context

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)
CHAT = "/api/ai-consultant/chat/"
CONVERSATION = "/api/ai-consultant/conversation/"
SUGGESTIONS = "/api/ai-consultant/suggestions/"


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def gemini_key(settings):
    settings.GEMINI_API_KEY = "test-key"
    settings.AI_CONSULTANT_ENABLED = True


@pytest.fixture
def gemini():
    """The google-genai client, mocked. `gemini.reply` sets the next answer."""
    with mock.patch("services.ai_consultant.genai.Client") as client_cls:
        models = client_cls.return_value.models
        models.generate_content.return_value = SimpleNamespace(text="Follow up with Acme today.")
        yield models.generate_content


@pytest.fixture
def ws(user):
    return user.profile.workspace


@pytest.fixture
def invoice(ws, user):
    counter = iter(range(1, 10_000))

    def _make(total, *, due_in=None, on=None, party_name="Acme"):
        party, _ = Party.objects.get_or_create(
            workspace=ws, display_name=party_name, defaults={"type": "customer"}
        )
        return Invoice.objects.create(
            workspace=ws,
            party=party,
            direction="incoming",
            invoice_number=f"INV-{next(counter):03d}",
            invoice_date=on or TODAY - timedelta(days=60),
            due_date=None if due_in is None else TODAY + timedelta(days=due_in),
            total_paise=total,
            review_status="confirmed",
            created_by=user,
        )

    return _make


# --- context builder -------------------------------------------------------------------------


class TestContext:
    def test_contains_workspace_name_and_sections(self, ws, invoice):
        invoice(1_50_000_00, due_in=-40)

        context = ai_context.build_financial_context(ws.id)

        assert context.startswith(f"BUSINESS FINANCIAL BRIEF — {ws.name}")
        for section in (
            "REVENUE",
            "RECEIVABLES",
            "PAYABLES",
            "CASH POSITION",
            "CLIENTS",
            "BUSINESS HEALTH",
            "ACTIVE ALERTS",
            "GOALS",
            "GST",
        ):
            assert f"\n{section}" in context
        assert "Fiscal Year: Apr 2026 – Mar 2027" in context
        assert "Overdue 30+ days: ₹1,50,000 — 1 invoice" in context  # Indian grouping, no paise
        assert "Acme: ₹1,50,000 (invoice INV-001, 40 days overdue)" in context

    def test_no_invoices_says_so_instead_of_zeros(self, ws):
        context = ai_context.build_financial_context(ws.id)

        assert "No invoices have been recorded yet" in context
        assert "No sales invoices recorded yet" in context
        assert "Opening cash balance not set" in context
        assert "Not enough data to score yet" in context
        assert "₹0" not in context

    def test_cash_section_when_balance_set(self, ws):
        ws.opening_cash_balance_paise = 2_00_000_00
        ws.opening_cash_balance_updated_at = TODAY
        ws.save()

        context = ai_context.build_financial_context(ws.id)

        assert "Current estimated balance: ₹2,00,000" in context
        assert "Lowest in the next 90 days: ₹2,00,000" in context

    def test_stays_compact(self, ws, invoice):
        for i in range(30):
            invoice(10_000_00 + i, due_in=-i, party_name=f"Client {i}")
        # ~1,500 tokens ≈ 1,200 words
        assert len(ai_context.build_financial_context(ws.id).split()) < 1200

    def test_no_strongest_area_when_all_scores_tie(self, ws, invoice):
        invoice(10_000_00, due_in=5)
        tied = {k: {"score": 50, "reason": "r"} for k in ai_context.DIMENSION_LABELS}
        score = {"overall_score": 50, "grade": "C", "as_of": TODAY, "score_data": tied}
        with mock.patch.object(ai_context.health_score, "compute_health_score", return_value=score):
            context = ai_context.build_financial_context(ws.id)
        assert "Weakest area" in context
        assert "Strongest area" not in context

    def test_inr_formatting(self):
        assert ai_context.inr(1_50_000_00) == "₹1,50,000"
        assert ai_context.inr(12_34_56_789) == "₹12,34,568"
        assert ai_context.inr(-23_000_00) == "-₹23,000"


class TestSuggestions:
    def test_exactly_five_defaults_without_conditions(self, ws):
        questions = ai_context.get_suggested_questions(ws.id)

        assert questions == [
            "How is my business doing overall?",
            "What should I focus on this week?",
            "Who are my best clients?",
            "What does my cash flow look like?",
            "How can I get paid faster?",
        ]

    def test_overdue_above_50k_asks_about_follow_ups(self, ws, invoice):
        invoice(60_000_00, due_in=-10)

        questions = ai_context.get_suggested_questions(ws.id)

        assert len(questions) == 5
        assert len(set(questions)) == 5
        assert questions[0] == "Which invoices should I follow up on today?"
        assert "How is my business doing overall?" in questions

    def test_alert_driven_questions(self, ws, invoice):
        invoice(60_000_00, due_in=-10)
        for alert_type in ("cash_flow_warning", "concentration_risk", "estimate_not_converted"):
            BusinessAlert.objects.create(
                workspace=ws,
                alert_type=alert_type,
                severity="warning",
                title="t",
                body="b",
                dedupe_key=alert_type,
            )

        questions = ai_context.get_suggested_questions(ws.id)

        assert len(questions) == 5
        assert "When will I run short on cash?" in questions
        assert "Is it risky to rely on one client?" in questions
        assert questions[-1] == "How is my business doing overall?"


# --- consultant service ----------------------------------------------------------------------


class TestChat:
    def test_saves_both_messages(self, ws, user, gemini):
        result = ai_consultant.chat(ws.id, user.pk, "How am I doing?")

        assert result["reply"] == "Follow up with Acme today."
        assert result["message_count"] == 2
        assert result["context_summary"] == f"BUSINESS FINANCIAL BRIEF — {ws.name}"
        assert "error" not in result
        messages = AIConversation.objects.get(workspace=ws, user=user).messages
        assert [m["role"] for m in messages] == ["user", "assistant"]
        assert messages[0]["content"] == "How am I doing?"
        assert all(m["timestamp"] for m in messages)

    def test_sends_context_history_and_settings(self, ws, user, gemini, settings):
        settings.GEMINI_MODEL = "gemini-test"
        ai_consultant.chat(ws.id, user.pk, "First?")
        ai_consultant.chat(ws.id, user.pk, "Second?")

        kwargs = gemini.call_args.kwargs
        assert kwargs["model"] == "gemini-test"
        config = kwargs["config"]
        assert config.temperature == 0.3
        assert config.max_output_tokens == 1024
        assert config.thinking_config.thinking_budget == 0  # the whole budget is the answer
        assert f"BUSINESS FINANCIAL BRIEF — {ws.name}" in config.system_instruction
        assert "ALWAYS cite specific numbers" in config.system_instruction
        roles = [c.role for c in kwargs["contents"]]
        assert roles == ["user", "model", "user"]
        assert kwargs["contents"][-1].parts[0].text == "Second?"

    def test_trims_to_10_exchanges(self, ws, user, gemini):
        for i in range(12):
            ai_consultant.chat(ws.id, user.pk, f"Question {i}")

        messages = AIConversation.objects.get(workspace=ws, user=user).messages
        assert len(messages) == 20
        assert messages[0]["content"] == "Question 2"
        assert messages[-2]["content"] == "Question 11"

    def test_gemini_failure_returns_error_and_saves_nothing(self, ws, user, gemini):
        gemini.side_effect = RuntimeError("quota exceeded: secret details")

        result = ai_consultant.chat(ws.id, user.pk, "Hello?")

        assert result["error"] is True
        assert result["reply"] == ai_consultant.ERROR_REPLY
        assert "secret" not in result["reply"]
        assert AIConversation.objects.get(workspace=ws, user=user).messages == []

    def test_missing_api_key_is_an_error_reply(self, ws, user, gemini, settings):
        settings.GEMINI_API_KEY = ""
        result = ai_consultant.chat(ws.id, user.pk, "Hello?")
        assert result["error"] is True
        gemini.assert_not_called()

    def test_empty_reply_is_an_error(self, ws, user, gemini):
        gemini.return_value = SimpleNamespace(text="  ")
        assert ai_consultant.chat(ws.id, user.pk, "Hello?")["error"] is True

    def test_audit_logs_lengths_only(self, ws, user, gemini):
        ai_consultant.chat(ws.id, user.pk, "Secret question")

        entry = AuditLog.objects.get(action="ai_chat")
        assert entry.entity_type == "workspace"
        assert entry.entity_id == ws.id
        assert entry.changes == {"message_length": 15, "reply_length": 26}

    def test_clear_keeps_the_row(self, ws, user, gemini):
        ai_consultant.chat(ws.id, user.pk, "Hello?")
        row = AIConversation.objects.get(workspace=ws, user=user)

        ai_consultant.clear_conversation(ws.id, user.pk)

        row.refresh_from_db()
        assert row.messages == []
        assert AIConversation.objects.filter(pk=row.pk).exists()


# --- API -------------------------------------------------------------------------------------


@pytest.fixture
def member_client(make_user, user):
    workspace = user.profile.workspace
    member = make_user(email="member@example.com", workspace_name="Member's own")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role="member")
    client = APIClient()
    client.force_login(member)
    response = client.post(
        "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
    )
    assert response.status_code == 200
    return client


class TestApi:
    def test_get_conversation_creates_it_with_suggestions(self, auth_client, ws, user):
        res = auth_client.get(CONVERSATION)

        assert res.status_code == 200
        data = res.json()["data"]
        assert data["message_count"] == 0
        assert data["messages"] == []
        assert len(data["suggested_questions"]) == 5
        assert data["has_data"] is False
        assert AIConversation.objects.filter(workspace=ws, user=user).exists()

    def test_chat(self, auth_client, gemini):
        res = auth_client.post(CHAT, {"message": "How am I doing?"}, format="json")

        assert res.status_code == 200
        data = res.json()["data"]
        assert data["reply"] == "Follow up with Acme today."
        assert data["message_count"] == 2
        assert "error" not in data
        messages = auth_client.get(CONVERSATION).json()["data"]["messages"]
        assert [m["content"] for m in messages] == ["How am I doing?", "Follow up with Acme today."]

    def test_chat_failure_is_200_with_error_flag(self, auth_client, gemini):
        gemini.side_effect = RuntimeError("boom")
        data = auth_client.post(CHAT, {"message": "Hi"}, format="json").json()["data"]
        assert data["error"] is True

    @pytest.mark.parametrize("body", [{"message": ""}, {"message": "   "}, {}, {"message": 5}])
    def test_empty_message_is_400(self, auth_client, gemini, body):
        res = auth_client.post(CHAT, body, format="json")
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "invalid_message"
        gemini.assert_not_called()

    def test_long_message_is_400(self, auth_client, gemini):
        assert auth_client.post(CHAT, {"message": "x" * 2001}, format="json").status_code == 400
        assert auth_client.post(CHAT, {"message": "x" * 2000}, format="json").status_code == 200

    def test_delete_clears(self, auth_client, gemini):
        auth_client.post(CHAT, {"message": "Hi"}, format="json")

        res = auth_client.delete(CONVERSATION)

        assert res.status_code == 200
        assert auth_client.get(CONVERSATION).json()["data"]["messages"] == []

    def test_rate_limit_21st_request_is_429(self, auth_client, gemini):
        for _ in range(20):
            assert auth_client.post(CHAT, {"message": "Hi"}, format="json").status_code == 200

        res = auth_client.post(CHAT, {"message": "Hi"}, format="json")

        assert res.status_code == 429
        assert res.json()["error"] == {
            "message": "Max 20 questions per hour.",
            "code": "rate_limit",
        }
        assert 0 < int(res["Retry-After"]) <= 3600
        assert gemini.call_count == 20

    def test_rate_limit_is_per_user(self, auth_client, member_client, gemini):
        for _ in range(20):
            auth_client.post(CHAT, {"message": "Hi"}, format="json")
        assert member_client.post(CHAT, {"message": "Hi"}, format="json").status_code == 200

    def test_member_can_chat_and_clear(self, member_client, gemini):
        assert member_client.post(CHAT, {"message": "Hi"}, format="json").status_code == 200
        assert member_client.delete(CONVERSATION).status_code == 200
        assert member_client.get(SUGGESTIONS).status_code == 200

    def test_conversations_are_per_user(self, auth_client, member_client, gemini):
        auth_client.post(CHAT, {"message": "Owner question"}, format="json")
        assert member_client.get(CONVERSATION).json()["data"]["messages"] == []

    def test_suggestions(self, auth_client):
        data = auth_client.get(SUGGESTIONS).json()["data"]
        assert len(data["suggestions"]) == 5

    def test_requires_login(self, api_client):
        for url in (CONVERSATION, SUGGESTIONS):
            assert api_client.get(url).status_code == 401
        assert api_client.post(CHAT, {"message": "Hi"}, format="json").status_code == 401

    @override_settings(AI_CONSULTANT_ENABLED=False)
    def test_disabled_is_503(self, auth_client, gemini, settings):
        settings.AI_CONSULTANT_ENABLED = False
        for res in (
            auth_client.get(CONVERSATION),
            auth_client.get(SUGGESTIONS),
            auth_client.delete(CONVERSATION),
            auth_client.post(CHAT, {"message": "Hi"}, format="json"),
        ):
            assert res.status_code == 503
            assert res.json()["error"] == {
                "message": "AI Consultant is not available.",
                "code": "ai_disabled",
            }
        gemini.assert_not_called()

    def test_me_reports_the_feature_flag(self, auth_client, settings):
        assert auth_client.get("/api/auth/me/").json()["data"]["features"] == {
            "ai_consultant": True
        }
        settings.AI_CONSULTANT_ENABLED = False
        assert auth_client.get("/api/auth/me/").json()["data"]["features"] == {
            "ai_consultant": False
        }
