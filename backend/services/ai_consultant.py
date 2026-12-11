"""AI Business Consultant (Phase 17E): a chat grounded in the workspace's real numbers.

Each message rebuilds the financial brief (services/ai_context.py; never cached), puts it
in the system instruction and sends the last 10 exchanges plus the new question to Gemini
(same SDK, key and model as document extraction). The conversation (one per user per
workspace) keeps a rolling window of the last 10 exchanges.

Privacy: the brief and the messages are never logged. The audit log records only the
lengths of the question and the reply. A failure is logged by exception type only, and the
user gets a generic reply.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from google import genai
from google.genai import types

from apps.workspaces.audit import log_action
from apps.workspaces.models import AIConversation
from services.ai_context import build_financial_context
from services.analytics import resolve_workspace

logger = logging.getLogger(__name__)

MAX_EXCHANGES = 10
MAX_MESSAGES = MAX_EXCHANGES * 2
MAX_OUTPUT_TOKENS = 1024
TEMPERATURE = 0.3
ERROR_REPLY = "I'm having trouble connecting right now. Please try again in a moment."

SYSTEM_PROMPT_TEMPLATE = """
You are an experienced CFO and business financial advisor for an Indian
small business. You have been given the following real financial data
about this business:

{financial_context}

Your rules:
1. ALWAYS cite specific numbers from the context above. Never give generic
   advice that could apply to any business.
2. Use Indian conventions: ₹ symbol, lakh/crore for large numbers,
   Indian fiscal year (April–March), GST terminology.
3. Be direct and concise. The owner is busy. Lead with the key point,
   then explain. 3–5 sentences unless a detailed breakdown is requested.
4. When asked about something not in the context, say clearly:
   "I don't have that data available — you can find it in the [Reports] section."
5. Never invent numbers. If a figure isn't in the context, say so.
6. When you give advice, make it specific and actionable. Not "follow up
   with clients" but "follow up with Acme Corp (₹65,000 overdue, 45 days)."
7. Acknowledge when the data picture is incomplete (e.g. no opening balance
   set, or fewer than 3 months of history).
8. Tone: professional but conversational. Like a trusted advisor, not a
   formal report.
"""


class ConsultantUnavailable(Exception):
    """Gemini isn't configured, failed, timed out or returned nothing."""


def get_conversation(workspace, user) -> AIConversation:
    """The (workspace, user) conversation, created on first use (race-safe).
    `user` may be a user or a user id."""
    user_id = getattr(user, "pk", user)
    try:
        conversation, _ = AIConversation.objects.get_or_create(workspace=workspace, user_id=user_id)
    except IntegrityError:  # created by a concurrent request
        conversation = AIConversation.objects.get(workspace=workspace, user_id=user_id)
    return conversation


def _contents(history: list[dict], message: str) -> list[types.Content]:
    contents = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in history[-MAX_MESSAGES:]
    ]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
    return contents


def _generate(system_prompt: str, contents: list[types.Content]) -> str:
    if not settings.GEMINI_API_KEY:
        raise ConsultantUnavailable("GEMINI_API_KEY is not set")
    timeout = settings.AI_CONSULTANT_TIMEOUT_SECONDS
    client = genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=timeout * 1000),
    )

    def call():
        return client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                temperature=TEMPERATURE,
                # No hidden "thinking": on gemini-3.5-flash it otherwise spends most of the
                # 1,024-token budget before answering and the reply is cut off mid-sentence.
                thinking_config=types.ThinkingConfig(thinking_budget=0),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )

    # Hard wall-clock deadline, retries included (same approach as extraction).
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(call)
    try:
        response = future.result(timeout=timeout)
    except FutureTimeout as exc:
        raise ConsultantUnavailable(f"timed out after {timeout}s") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    text = (getattr(response, "text", None) or "").strip()
    if not text:
        raise ConsultantUnavailable("empty response")
    return text


def chat(workspace_id, user_id, user_message: str, request=None) -> dict:
    """Ask a question; returns {reply, context_summary, message_count} and, on failure,
    error=True with a generic reply. Never raises. `request` attributes the audit entry."""
    try:
        workspace = resolve_workspace(workspace_id)
        conversation = get_conversation(workspace, user_id)
    except Exception:  # noqa: BLE001 — the chat endpoint must never 500
        logger.exception("AI consultant: could not load the conversation")
        return {"reply": ERROR_REPLY, "error": True, "message_count": 0, "context_summary": ""}

    try:
        context = build_financial_context(workspace)
        reply = _generate(
            SYSTEM_PROMPT_TEMPLATE.format(financial_context=context),
            _contents(conversation.messages, user_message),
        )
    except Exception as exc:  # noqa: BLE001 — never expose API errors (or the context)
        logger.warning("AI consultant reply failed: %s", type(exc).__name__)
        return {
            "reply": ERROR_REPLY,
            "error": True,
            "message_count": len(conversation.messages),
            "context_summary": "",
        }

    now = timezone.now().isoformat()
    with transaction.atomic():
        # Re-read under a lock: another tab may have added messages meanwhile.
        conversation = AIConversation.objects.select_for_update().get(pk=conversation.pk)
        conversation.messages = [
            *conversation.messages,
            {"role": "user", "content": user_message, "timestamp": now},
            {"role": "assistant", "content": reply, "timestamp": timezone.now().isoformat()},
        ][-MAX_MESSAGES:]
        conversation.save(update_fields=["messages", "updated_at"])

    log_action(
        request,
        workspace,
        "ai_chat",
        {"message_length": len(user_message), "reply_length": len(reply)},
        entity_type="workspace",
        entity_id=workspace.id,
        workspace=workspace,
    )
    return {
        "reply": reply,
        "context_summary": context.split("\n", 1)[0],
        "message_count": len(conversation.messages),
    }


def clear_conversation(workspace_id, user_id) -> None:
    """Forget the history; the row stays."""
    workspace = resolve_workspace(workspace_id)
    AIConversation.objects.filter(
        workspace=workspace, user_id=getattr(user_id, "pk", user_id)
    ).update(messages=[], updated_at=timezone.now())
