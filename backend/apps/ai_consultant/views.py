"""AI Business Consultant API (Phase 17E). Every role may use it; all data is the caller's
active workspace, and each user has their own conversation.

GET    /api/ai-consultant/conversation/   {message_count, messages (last 10), suggested_questions}
DELETE /api/ai-consultant/conversation/   clear the history
POST   /api/ai-consultant/chat/           {"message": str ≤ 2000} → {reply, context_summary,
                                          message_count, error?}; 20 per user per hour (429)
GET    /api/ai-consultant/suggestions/    {"suggestions": [5 questions]}

With settings.AI_CONSULTANT_ENABLED off, every endpoint is 503 "ai_disabled".
"""

import time

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.membership import ALL_ROLES
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.views import EnvelopeMixin
from services import ai_consultant
from services.ai_context import get_suggested_questions, has_invoices

MAX_MESSAGE_LENGTH = 2000
VISIBLE_MESSAGES = 10
RATE_WINDOW_SECONDS = 3600


class ConsultantDisabled(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "ai_disabled"
    default_detail = "AI Consultant is not available."


class InvalidMessage(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "invalid_message"
    default_detail = "Enter a question."


class RateLimited(Throttled):
    default_code = "rate_limit"

    def __init__(self, wait: int):
        # Not Throttled.__init__: that appends "Expected available in N seconds." to the
        # message. The wait still reaches the client as the Retry-After header.
        APIException.__init__(self, detail="Max 20 questions per hour.")
        self.wait = wait


def check_rate_limit(user_id) -> None:
    """Fixed one-hour windows per user, counted in the Django cache (per process with the
    default local-memory cache). Raises 429 with Retry-After once the limit is reached."""
    limit = settings.AI_CONSULTANT_RATE_LIMIT_PER_HOUR
    now = int(time.time())
    window = now // RATE_WINDOW_SECONDS
    key = f"ai-consultant-rate:{user_id}:{window}"
    cache.add(key, 0, timeout=RATE_WINDOW_SECONDS + 60)
    try:
        count = cache.incr(key)
    except ValueError:  # evicted between add and incr
        cache.set(key, 1, timeout=RATE_WINDOW_SECONDS + 60)
        count = 1
    if count > limit:
        raise RateLimited(wait=(window + 1) * RATE_WINDOW_SECONDS - now)


class ConsultantView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    required_roles = {"POST": ALL_ROLES, "DELETE": ALL_ROLES}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # authentication and roles first
        if not settings.AI_CONSULTANT_ENABLED:
            raise ConsultantDisabled()


class ConversationView(ConsultantView):
    def get(self, request: Request) -> Response:
        workspace = self.get_workspace()
        conversation = ai_consultant.get_conversation(workspace, request.user)
        return Response(
            {
                "message_count": len(conversation.messages),
                "messages": conversation.messages[-VISIBLE_MESSAGES:],
                "suggested_questions": get_suggested_questions(workspace),
                "has_data": has_invoices(workspace),
            }
        )

    def delete(self, request: Request) -> Response:
        ai_consultant.clear_conversation(self.get_workspace(), request.user)
        return Response({"message_count": 0, "messages": []})


class ChatView(ConsultantView):
    def post(self, request: Request) -> Response:
        message = request.data.get("message") if hasattr(request.data, "get") else None
        if not isinstance(message, str) or not message.strip():
            raise InvalidMessage()
        message = message.strip()
        if len(message) > MAX_MESSAGE_LENGTH:
            raise InvalidMessage(f"Keep your question under {MAX_MESSAGE_LENGTH} characters.")
        check_rate_limit(request.user.pk)
        result = ai_consultant.chat(self.get_workspace(), request.user.pk, message, request)
        if not result.get("error"):
            result.pop("error", None)
        return Response(result)


class SuggestionsView(ConsultantView):
    def get(self, request: Request) -> Response:
        return Response({"suggestions": get_suggested_questions(self.get_workspace())})
