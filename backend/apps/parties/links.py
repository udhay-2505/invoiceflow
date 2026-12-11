"""Party-level public links (Phase 13): the client portal and the reminder unsubscribe link.

Both are TimestampSigner tokens carrying only the party id; the workspace comes from the
party record, so no workspace id is ever put in a link.
- Client portal: valid 90 days; stored on the party, so regenerating replaces the old link and
  revoking (clearing it) kills it immediately.
- Unsubscribe: valid 90 days; not stored (a fresh one goes in every reminder email).
"""

from __future__ import annotations

from datetime import timedelta

from django.core import signing
from django.db import transaction
from django.utils import timezone

from apps.parties.models import Party
from apps.workspaces import portal
from apps.workspaces.email import public_url

CLIENT_PORTAL_SALT = "invoiceflow.client-portal"
UNSUBSCRIBE_SALT = "invoiceflow.reminder-unsubscribe"
LINK_MAX_AGE = timedelta(days=90)


# --- client portal ----------------------------------------------------------------


def portal_path(party: Party) -> str | None:
    return f"/client-portal/{party.portal_token}" if party.portal_token else None


@transaction.atomic
def generate_portal_link(party: Party) -> Party:
    """Issue a new link (replacing any previous one)."""
    party = Party.objects.select_for_update().get(pk=party.pk)
    party.portal_token = portal.make_token(CLIENT_PORTAL_SALT, party.id)
    party.portal_token_created_at = timezone.now()
    party.save(update_fields=["portal_token", "portal_token_created_at", "updated_at"])
    return party


@transaction.atomic
def revoke_portal_link(party: Party) -> bool:
    party = Party.objects.select_for_update().get(pk=party.pk)
    if not party.portal_token:
        return False
    party.portal_token = ""
    party.portal_token_created_at = None
    party.save(update_fields=["portal_token", "portal_token_created_at", "updated_at"])
    return True


class InvalidLink(portal.InvalidToken):
    pass


def party_for_portal_token(token: str) -> Party:
    """The party behind a valid, current (not revoked/replaced) client-portal token."""
    try:
        party_id = portal.object_id_for(CLIENT_PORTAL_SALT, token, LINK_MAX_AGE)
    except portal.InvalidToken as exc:
        raise InvalidLink(expired=exc.expired) from exc
    party = Party.objects.select_related("workspace").filter(pk=party_id).first()
    if party is None or not party.portal_token or party.portal_token != token:
        raise InvalidLink()
    return party


# --- unsubscribe ------------------------------------------------------------------


def unsubscribe_token(party: Party) -> str:
    return signing.TimestampSigner(salt=UNSUBSCRIBE_SALT).sign(str(party.id))


def unsubscribe_url(party: Party) -> str | None:
    """The public unsubscribe link, or None on a localhost install (unusable by clients)."""
    return public_url(f"/unsubscribe/{unsubscribe_token(party)}")


class ExpiredUnsubscribe(Exception):
    """A genuine link that is too old; carries the party so the page can say whom to ask."""

    def __init__(self, party: Party | None):
        super().__init__("Unsubscribe link expired.")
        self.party = party


def party_for_unsubscribe(token: str) -> Party:
    signer = signing.TimestampSigner(salt=UNSUBSCRIBE_SALT)
    try:
        party_id = signer.unsign(token, max_age=LINK_MAX_AGE)
    except signing.SignatureExpired as exc:
        party_id = signer.unsign(token)  # genuine but old: still identify the sender
        raise ExpiredUnsubscribe(
            Party.objects.select_related("workspace").filter(pk=party_id).first()
        ) from exc
    except signing.BadSignature as exc:
        raise InvalidLink() from exc
    party = Party.objects.select_related("workspace").filter(pk=party_id).first()
    if party is None:
        raise InvalidLink()
    return party


@transaction.atomic
def opt_out(party: Party) -> tuple[Party, bool]:
    """Stop reminders for the party. Returns (party, changed) — idempotent."""
    party = Party.objects.select_for_update().select_related("workspace").get(pk=party.pk)
    if party.reminder_opt_out:
        return party, False
    party.reminder_opt_out = True
    party.reminder_opt_out_at = timezone.now()
    party.save(update_fields=["reminder_opt_out", "reminder_opt_out_at", "updated_at"])
    return party, True
