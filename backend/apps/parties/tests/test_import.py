"""Excel import of parties: template, preview, confirm."""

import io
import json
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook
from rest_framework.test import APIClient

from apps.parties.models import Party
from apps.workspaces.models import AuditLog, WorkspaceMembership

pytestmark = pytest.mark.django_db

BASE = "/api/parties/import"
HEADER = ["Name*", "GSTIN", "PAN", "Email", "Phone", "Address", "City", "State", "Pincode",
          "Party Type"]  # fmt: skip


def xlsx(rows, header=HEADER, name="parties.xlsx") -> SimpleUploadedFile:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    workbook.save(out)
    return SimpleUploadedFile(name, out.getvalue())


def row(name="Mehta Exports", gstin="", pan="", email="", phone="", address="", city="",
        state="", pincode="", party_type=""):  # fmt: skip
    return [name, gstin, pan, email, phone, address, city, state, pincode, party_type]


def preview(client, rows, **kwargs):
    response = client.post(f"{BASE}/preview/", {"file": xlsx(rows, **kwargs)}, format="multipart")
    return response


def confirm(client, rows, decisions=None):
    data = {"file": xlsx(rows)}
    if decisions is not None:
        data["decisions"] = json.dumps(decisions)
    return client.post(f"{BASE}/confirm/", data, format="multipart")


@pytest.fixture
def member_client(make_user, user):
    workspace = user.profile.workspace
    member = make_user(email="member@example.com", workspace_name="Member's own")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role="member")
    client = APIClient()
    client.force_login(member)
    assert (
        client.post(
            "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
        ).status_code
        == 200
    )
    return client


class TestTemplate:
    def test_download(self, auth_client):
        response = auth_client.get(f"{BASE}/template/")
        assert response.status_code == 200
        assert 'filename="parties_template.xlsx"' in response["Content-Disposition"]
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook["Parties"]
        assert [c.value for c in sheet[1]] == HEADER
        assert sheet["A2"].value == "Sharma Textiles Pvt Ltd"  # the sample row
        assert "Instructions" in workbook.sheetnames

    def test_the_untouched_template_has_nothing_to_import(self, auth_client):
        template = auth_client.get(f"{BASE}/template/").content
        response = auth_client.post(
            f"{BASE}/preview/",
            {"file": SimpleUploadedFile("t.xlsx", template)},
            format="multipart",
        )
        assert response.status_code == 422
        assert "No rows to import" in response.json()["error"]["fields"]["file"][0]

    def test_sample_row_is_ignored_next_to_real_rows(self, auth_client):
        template = load_workbook(io.BytesIO(auth_client.get(f"{BASE}/template/").content))
        template["Parties"].append(row(name="Real Party"))
        out = io.BytesIO()
        template.save(out)
        response = auth_client.post(
            f"{BASE}/preview/",
            {"file": SimpleUploadedFile("t.xlsx", out.getvalue())},
            format="multipart",
        )
        data = response.json()["data"]
        assert data["sample_rows"] == [2]
        assert [r["values"]["name"] for r in data["rows"]] == ["Real Party"]


class TestPreview:
    def test_new_rows_are_cleaned(self, auth_client):
        response = preview(
            auth_client,
            [
                row(
                    name="  Mehta   Exports ",
                    gstin="27aapfu0939f1zv",
                    email=" Accounts@Mehta.example ",
                    phone=9876543210,
                    address="12 MG Road",
                    city="Pune",
                    state="Maharashtra",
                    pincode=411001,
                    party_type="Supplier",
                )
            ],
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data["counts"] == {"new": 1, "duplicate": 0, "error": 0}
        entry = data["rows"][0]
        assert entry["row"] == 2 and entry["status"] == "new"
        assert entry["values"] == {
            "name": "Mehta Exports",
            "gstin": "27AAPFU0939F1ZV",
            "pan": "AAPFU0939F",  # from the GSTIN
            "email": "accounts@mehta.example",
            "phone": "9876543210",
            "address": "12 MG Road\nPune, Maharashtra 411001",
            "type": "supplier",
        }
        assert not Party.objects.filter(display_name="Mehta Exports").exists()  # nothing saved

    @pytest.mark.parametrize(
        ("cells", "column"),
        [
            ({"name": "", "email": "a@b.example"}, "name"),
            ({"gstin": "27AAPFU0939F1ZX"}, "gstin"),
            ({"gstin": "27AAPFU0939F1Z"}, "gstin"),
            ({"email": "not-an-email"}, "email"),
            ({"phone": "12"}, "phone"),
            ({"pan": "ABC"}, "pan"),
            ({"gstin": "27AAPFU0939F1ZV", "pan": "ABCPE1234F"}, "pan"),
            ({"pincode": "4110"}, "pincode"),
            ({"party_type": "vendor-ish"}, "type"),
            ({"name": "x" * 256}, "name"),
        ],
    )
    def test_errors(self, auth_client, cells, column):
        response = preview(auth_client, [row(**cells), row(name="Fine Co")])
        data = response.json()["data"]
        assert data["rows"][0]["status"] == "error"
        assert column in data["rows"][0]["errors"]
        assert data["rows"][1]["status"] == "new"

    def test_duplicates_by_gstin_and_by_name(self, auth_client, party):
        Party.objects.create(
            workspace=party.workspace, type="supplier", display_name="Old Name Ltd",
            gstin="27AAPFU0939F1ZV",
        )  # fmt: skip
        response = preview(
            auth_client,
            [
                row(name="New Name Ltd", gstin="27AAPFU0939F1ZV"),  # same GSTIN
                row(name="sharma   TEXTILES"),  # same name, case/space-insensitive
                row(name="Brand New"),
            ],
        )
        rows = response.json()["data"]["rows"]
        assert [r["status"] for r in rows] == ["duplicate", "duplicate", "new"]
        assert rows[0]["match"]["name"] == "Old Name Ltd"
        assert rows[1]["match"]["id"] == str(party.id)

    def test_row_without_gstin_matches_a_party_with_one(self, auth_client, party):
        party.gstin = "27AAPFU0939F1ZV"
        party.save()
        entry = preview(auth_client, [row(name="sharma textiles")]).json()["data"]["rows"][0]
        assert entry["status"] == "duplicate"
        assert entry["match"]["id"] == str(party.id)

    def test_same_name_different_gstin_is_new(self, auth_client, party):
        party.gstin = "27AAPFU0939F1ZV"
        party.save()
        rows = preview(auth_client, [row(name="Sharma Textiles", gstin="29AABCG7788K1ZT")])
        entry = rows.json()["data"]["rows"][0]
        assert entry["status"] == "new"
        assert "different GSTIN" in entry["warnings"][0]

    def test_repeated_rows_in_the_file(self, auth_client):
        rows = preview(
            auth_client,
            [row(name="A Co"), row(name="a co"), row(name="B", gstin="27AAPFU0939F1ZV"),
             row(name="B Again", gstin="27AAPFU0939F1ZV")],
        ).json()["data"]["rows"]  # fmt: skip
        assert [r["status"] for r in rows] == ["new", "error", "new", "error"]
        assert rows[1]["errors"]["name"] == "Same party as row 2 of this file."
        assert rows[3]["errors"]["name"] == "Same party as row 4 of this file."

    def test_other_workspace_parties_never_match(self, auth_client, other_user):
        Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Mehta Exports"
        )
        rows = preview(auth_client, [row()]).json()["data"]["rows"]
        assert rows[0]["status"] == "new"

    def test_columns_matched_by_header_in_any_order(self, auth_client):
        response = preview(
            auth_client,
            [["customer", "Reordered Ltd", "x@y.example"]],
            header=["party type", "NAME", "E-mail"],
        )
        entry = response.json()["data"]["rows"][0]
        assert entry["values"]["name"] == "Reordered Ltd"
        assert entry["values"]["type"] == "customer"
        assert entry["values"]["email"] == ""  # unknown header "E-mail" is ignored

    @pytest.mark.parametrize(
        ("upload", "message"),
        [
            (lambda: xlsx([row()], header=["GSTIN", "Email"]), "Missing column: Name"),
            (lambda: SimpleUploadedFile("p.xlsx", b"not a workbook"), "can't be read"),
            (lambda: SimpleUploadedFile("p.csv", b"a,b"), "Excel .xlsx"),
            (lambda: xlsx([row(name=f"P{n}") for n in range(1001)]), "at most 1000"),
            (lambda: xlsx([]), "No rows to import"),
        ],
    )
    def test_bad_files(self, auth_client, upload, message):
        response = auth_client.post(f"{BASE}/preview/", {"file": upload()}, format="multipart")
        assert response.status_code == 422
        assert message in response.json()["error"]["fields"]["file"][0]

    def test_zip_bomb_is_rejected_before_parsing(self, auth_client):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            # 60 MB of zeros compresses to ~60 KB: well under the 5 MB upload limit.
            archive.writestr("xl/sharedStrings.xml", b"\0" * (60 * 1024 * 1024))
        upload = SimpleUploadedFile("bomb.xlsx", buffer.getvalue())
        assert upload.size < 1024 * 1024
        response = auth_client.post(f"{BASE}/preview/", {"file": upload}, format="multipart")
        assert response.status_code == 422
        assert "too large to import" in response.json()["error"]["fields"]["file"][0]

    def test_no_file(self, auth_client):
        response = auth_client.post(f"{BASE}/preview/", {}, format="multipart")
        assert response.status_code == 422

    def test_1000_rows_is_fine(self, auth_client):
        response = preview(auth_client, [row(name=f"P{n}") for n in range(1000)])
        assert response.status_code == 200
        assert response.json()["data"]["counts"]["new"] == 1000


class TestConfirm:
    def test_creates_updates_and_skips(self, auth_client, party, user):
        other = Party.objects.create(
            workspace=party.workspace, type="customer", display_name="Skip Me",
            email="keep@skip.example",
        )  # fmt: skip
        rows = [
            row(name="Mehta Exports", gstin="27AAPFU0939F1ZV", city="Pune", party_type="both"),
            row(name="Sharma Textiles", email="new@sharma.example", phone="+91 98765 43210",
                address="1 New Road"),
            row(name="Skip Me", email="changed@skip.example"),
            row(name="", email="broken"),
        ]  # fmt: skip
        response = confirm(auth_client, rows, {"3": "update", "4": "skip"})
        assert response.status_code == 200, response.json()
        summary = response.json()["data"]
        assert {k: summary[k] for k in ("created", "updated", "skipped", "errors")} == {
            "created": 1,
            "updated": 1,
            "skipped": 1,
            "errors": 1,
        }
        mehta = Party.objects.get(display_name="Mehta Exports")
        assert (mehta.workspace_id, mehta.type, mehta.pan) == (
            user.profile.workspace.id,
            "both",
            "AAPFU0939F",
        )
        assert mehta.billing_address == "Pune"
        party.refresh_from_db()
        assert (party.email, party.phone, party.billing_address) == (
            "new@sharma.example",
            "+91 98765 43210",
            "1 New Road",
        )
        other.refresh_from_db()
        assert other.email == "keep@skip.example"

        created = AuditLog.objects.get(entity_id=mehta.id, action="created")
        assert created.changes["source"] == "excel_import"
        updated = AuditLog.objects.get(entity_id=party.id, action="updated")
        assert updated.changes["email"] == {"before": "", "after": "new@sharma.example"}

    def test_update_keeps_the_stored_spelling_of_the_name(self, auth_client, party):
        confirm(auth_client, [row(name="SHARMA  textiles", email="a@b.example")], {"2": "update"})
        party.refresh_from_db()
        assert (party.display_name, party.email) == ("Sharma Textiles", "a@b.example")

    def test_update_by_gstin_renames(self, auth_client, party):
        party.gstin = "27AAPFU0939F1ZV"
        party.save()
        confirm(
            auth_client,
            [row(name="Sharma Textiles Pvt Ltd", gstin="27AAPFU0939F1ZV")],
            {"2": "update"},
        )
        party.refresh_from_db()
        assert party.display_name == "Sharma Textiles Pvt Ltd"

    def test_duplicates_default_to_skip(self, auth_client, party):
        summary = confirm(auth_client, [row(name="Sharma Textiles", email="x@y.example")])
        assert summary.json()["data"]["skipped"] == 1
        party.refresh_from_db()
        assert party.email == ""

    def test_blank_cells_keep_existing_values(self, auth_client, party):
        party.email, party.billing_address = "old@sharma.example", "Old address"
        party.save()
        confirm(auth_client, [row(name="Sharma Textiles", phone="9876543210")], {"2": "update"})
        party.refresh_from_db()
        assert (party.email, party.billing_address, party.phone) == (
            "old@sharma.example",
            "Old address",
            "9876543210",
        )

    def test_confirm_revalidates(self, auth_client, party):
        """A row that was new at preview but now matches is skipped, not duplicated."""
        rows = [row(name="Fresh Co")]
        assert preview(auth_client, rows).json()["data"]["rows"][0]["status"] == "new"
        Party.objects.create(workspace=party.workspace, type="customer", display_name="Fresh Co")
        summary = confirm(auth_client, rows).json()["data"]
        assert (summary["created"], summary["skipped"]) == (0, 1)
        assert Party.objects.filter(display_name="Fresh Co").count() == 1

    def test_bad_decisions(self, auth_client):
        response = auth_client.post(
            f"{BASE}/confirm/", {"file": xlsx([row()]), "decisions": "{nope"}, format="multipart"
        )
        assert response.status_code == 422
        response = confirm(auth_client, [row()], {"2": "delete"})
        assert response.status_code == 422

    def test_member_cannot_import(self, member_client):
        assert member_client.get(f"{BASE}/template/").status_code == 200
        assert preview(member_client, [row()]).status_code == 403
        assert confirm(member_client, [row()]).status_code == 403
        assert not Party.objects.filter(display_name="Mehta Exports").exists()

    def test_never_writes_to_another_workspace(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Mehta Exports"
        )
        confirm(auth_client, [row(email="mine@mehta.example")], {"2": "update"})
        theirs.refresh_from_db()
        assert theirs.email == ""
        assert Party.objects.filter(display_name="Mehta Exports").count() == 2


class TestPanField:
    def test_party_api_accepts_and_validates_pan(self, auth_client):
        response = auth_client.post(
            "/api/parties/",
            {"type": "customer", "display_name": "Pan Co", "pan": "aapfu0939f"},
            format="json",
        )
        assert response.status_code == 201, response.json()
        assert response.json()["data"]["pan"] == "AAPFU0939F"
        response = auth_client.post(
            "/api/parties/",
            {"type": "customer", "display_name": "Bad Pan", "pan": "123"},
            format="json",
        )
        assert response.status_code == 422
