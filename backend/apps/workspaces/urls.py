from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.workspaces import team_views, views

router = DefaultRouter()
router.include_root_view = False
router.register("workspace/tax-rates", views.TaxRateViewSet, basename="workspace-tax-rate")
router.register(
    "workspace/recurring-items", views.RecurringCashItemViewSet, basename="workspace-recurring-item"
)

urlpatterns = [
    path("audit-log/", views.AuditLogView.as_view(), name="audit-log"),
    path("workspace/settings/", views.WorkspaceSettingsView.as_view(), name="workspace-settings"),
    path(
        "workspace/opening-balance/",
        views.OpeningBalanceView.as_view(),
        name="workspace-opening-balance",
    ),
    path("workspace/logo/", views.WorkspaceLogoView.as_view(), name="workspace-logo"),
    path(
        "workspace/logo/serve/", views.WorkspaceLogoServeView.as_view(), name="workspace-logo-serve"
    ),
    # Phase 15: team, invitations, workspace switcher
    path("workspaces/", team_views.WorkspaceListView.as_view(), name="workspace-list"),
    path("workspaces/switch/", team_views.WorkspaceSwitchView.as_view(), name="workspace-switch"),
    path("workspaces/members/", team_views.MemberListView.as_view(), name="workspace-members"),
    path(
        "workspaces/members/<uuid:pk>/",
        team_views.MemberDetailView.as_view(),
        name="workspace-member",
    ),
    path(
        "workspaces/invitations/",
        team_views.InvitationListView.as_view(),
        name="workspace-invitations",
    ),
    path(
        "workspaces/invitations/<uuid:pk>/",
        team_views.InvitationDetailView.as_view(),
        name="workspace-invitation",
    ),
    path(
        "workspaces/invitations/<uuid:pk>/resend/",
        team_views.InvitationResendView.as_view(),
        name="workspace-invitation-resend",
    ),
    path("accept-invite/<str:token>/", team_views.AcceptInviteView.as_view(), name="accept-invite"),
    *router.urls,
]
