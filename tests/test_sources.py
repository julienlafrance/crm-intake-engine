"""Reading a source: who was met, what the model sees, what makes a new version."""

from datetime import date

import pytest

import dataset
from crm_intake.sources import from_call, from_mail, from_note, from_note_file, ignored_reason, source_link
from crm_intake.sources.mail import SENDER_MENTION
from crm_intake.sources.model import clock, met_from_title

from .helpers import mail

CALL = dataset.read("sources/call")
ADVISER = "maelle.darvigeon@sandriac-conseil.example"


def test_a_call_keeps_who_was_met_and_what_was_said():
    source = from_call(CALL)
    assert source.identity == "call:demo-0001" and source.anchor == date(2026, 11, 18)
    assert source.met == [{"name": "Maëlle Darvigeon", "email": ADVISER}]
    assert f"- Maëlle Darvigeon ({ADVISER}), external" in source.text
    assert "Basile Hautrivel: C'est mieux que prévu." in source.text


def test_the_model_never_reads_the_summary_of_a_transcribed_call():
    assert "Next call before Christmas" not in from_call(CALL).text
    without = from_call({**CALL, "transcript": []})
    assert "Next call before Christmas" in without.text


def test_the_version_of_a_call_is_what_was_said():
    source = from_call(CALL)
    later = from_call({**CALL, "started_at": "2026-12-01T09:00:00Z", "summary": "Another summary"})
    longer = from_call({**CALL, "transcript": [*CALL["transcript"], {"speaker": "", "text": "Une phrase de plus."}]})
    assert later.content_hash == source.content_hash
    assert longer.content_hash != source.content_hash and longer.identity == source.identity


def test_the_day_of_a_call_is_the_local_day():
    assert from_call({**CALL, "started_at": "2026-11-18T23:30:00Z"}).anchor == date(2026, 11, 19)


def test_a_colleague_is_never_met_and_their_address_stays_private():
    colleague = {"name": "Elvire Quillerac", "email": "Elvire.Quillerac@alderquay.example", "external": True}
    source = from_call({**CALL, "participants": [colleague]})
    assert source.met == [{"name": "Maëlle Darvigeon", "email": None}]  # nobody external: the title names her
    assert "- Elvire Quillerac, internal" in source.text and "alderquay.example" not in source.text.lower()
    assert source.excluded_emails == ["elvire.quillerac@alderquay.example"]


@pytest.mark.parametrize(
    "title, met",
    [
        ("Visio Maëlle Darvigeon", "Maëlle Darvigeon"),
        ("Déjeuner avec Ophélie Saulneret (Meridune)", "Ophélie Saulneret"),
        ("Visio Maëlle Darvigeon 3", "Maëlle Darvigeon"),
        ("Visio Maëlle Darvigeon n° 2", "Maëlle Darvigeon"),
        ("Visio Maëlle Darvigeon - Zoom", "Maëlle Darvigeon"),
        ("Visio Maëlle", None),  # a first name alone is not enough
        ("Point dossiers", None),
        ("Visio", None),
    ],
)
def test_the_person_named_in_a_title(title, met):
    assert met_from_title(title) == ([{"name": met, "email": None}] if met else [])


def test_a_quote_links_to_the_second_it_was_said():
    source = from_call(CALL)
    link = source_link(source, "la fille du fondateur devient présidente")
    assert (link.url, link.spoken_at) == ("https://recordings.example/demo-0001?t=41", "0:41")
    assert source_link(source, "Phrase jamais dite").url == source.url
    assert source_link(from_note("Texte", "2026-11-18", "", "Note"), "Texte").url is None
    assert clock(3725) == "1:02:05"


def test_a_typed_note_is_identified_by_its_content():
    note = from_note("- Un point", "2026-11-18", "Basile", "Point")
    assert note.identity == from_note("  - Un   point ", "2026-12-01", "Elvire", "Point").identity
    assert note.identity != from_note("- Deux points", "2026-11-18", "Basile", "Point").identity


def test_a_note_file_needs_its_front_matter():
    assert dataset.source("note").met == [{"name": "Prosper Kelbrun", "email": None}]
    with pytest.raises(ValueError):
        from_note_file("- no front matter")


def test_a_note_never_injects_html():
    assert "<script>" not in from_note("- <script>x</script>", "2026-11-18", "<b>", "Note").body_html


def test_an_external_sender_is_a_person_with_a_certain_address():
    source = dataset.source("mail")
    assert source.sender["email"] == "nestor.basterac@orvanche-textile.example" and not source.may_change_stage


def test_a_colleague_s_mail_is_a_source_not_a_contact():
    message = mail(
        "Elvire Quillerac",
        "elvire.quillerac@alderquay.example",
        "Tirovane",
        "Vu hier.\nElvire.Quillerac@alderquay.example",
    )
    source = from_mail(message)
    assert source.sender is None and source.from_staff and source.may_change_stage
    assert "alderquay.example" not in source.text.lower() and SENDER_MENTION in source.text


@pytest.mark.parametrize(
    "name, address", [("Service Conformité", "x@a.example"), ("", "no-reply@a.example"), ("", "team+x@a.example")]
)
def test_a_service_address_is_never_a_contact(name, address):
    assert from_mail(mail(name, address, "Avis", "Texte")).sender is None


def test_an_escaped_tag_in_an_html_mail_stays_text():
    message = mail("N", "n@a.example", "Objet", "")
    message["uniqueBody"] = {"contentType": "html", "content": "<p>Marge &lt; 5 % et &gt; 3 %</p>"}
    assert "Marge < 5 % et > 3 %" in from_mail(message).text


def test_a_mail_keeps_its_identity_when_it_moves():
    message = mail("N", "n@a.example", "Objet", "Texte")
    assert from_mail(message).identity == from_mail({**message, "id": "another-folder"}).identity


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"headers": {"Auto-Submitted": "auto-replied"}}, "automatic mail"),
        ({"headers": {"List-Unsubscribe": "<x>"}}, "newsletter or mailing list"),
        ({"headers": {"Precedence": "bulk"}}, "newsletter or mailing list"),
        ({"isDraft": True}, "draft"),
        ({"address": "Intake@alderquay.example"}, "sent by the intake mailbox itself"),
        ({"headers": {"Auto-Submitted": "no"}}, None),
    ],
)
def test_automatic_mails_never_reach_the_model(fields, reason):
    address = fields.pop("address", "n@a.example")
    assert ignored_reason(mail("N", address, "Objet", "Texte", **fields)) == reason
