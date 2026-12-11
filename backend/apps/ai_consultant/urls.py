from django.urls import path

from apps.ai_consultant import views

urlpatterns = [
    path(
        "ai-consultant/conversation/",
        views.ConversationView.as_view(),
        name="ai-consultant-conversation",
    ),
    path("ai-consultant/chat/", views.ChatView.as_view(), name="ai-consultant-chat"),
    path(
        "ai-consultant/suggestions/",
        views.SuggestionsView.as_view(),
        name="ai-consultant-suggestions",
    ),
]
