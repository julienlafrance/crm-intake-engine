"""The registry decides whether an unknown company may be proposed. Offline: answers are invented."""

from types import SimpleNamespace

import pytest
import requests

from crm_intake.registry import FOUND, HOMONYMS, NOT_FOUND, UNAVAILABLE, lookup, select


def company(name, number="000417293", workforce="21", status="A", legal="5710", acronym=None):
    return {
        "siren": number,
        "nom_complet": name,
        "nom_raison_sociale": name,
        "sigle": acronym,
        "etat_administratif": status,
        "tranche_effectif_salarie": workforce,
        "nature_juridique": legal,
        "siege": {"libelle_commune": "VALBRESSON"},
    }


def test_one_active_company_of_that_exact_name_is_found():
    found = select("Rivandel Voiles", [company("RIVANDEL VOILES"), company("RIVANDEL VOILES ET LOISIRS", "000417294")])
    assert found.status == FOUND and found.entry["number"] == "000417293"
    assert found.entry["workforce"] == "50-99 employees" and "VALBRESSON" in found.summary()


def test_an_acronym_counts_as_a_name():
    assert select("RVX", [company("RIVANDEL VOILES", acronym="RVX")]).status == FOUND


@pytest.mark.parametrize(
    "results, status",
    [
        ([], NOT_FOUND),
        ([company("RIVANDEL VOILES", status="C")], NOT_FOUND),  # closed
        ([company("RIVANDEL VOILES", workforce="01")], NOT_FOUND),  # fewer than ten employees
        ([company("RIVANDEL VOILES", workforce=None)], NOT_FOUND),
        ([company("RIVANDEL VOILES", legal="6540")], NOT_FOUND),  # property holding
        ([company("RIVANDEL VOILES"), company("RIVANDEL VOILES", "000417294")], HOMONYMS),
    ],
)
def test_doubt_proposes_nothing(results, status):
    found = select("Rivandel Voiles", results)
    assert found.status == status and found.entry is None and "creation not proposed" in found.reason()


def test_a_failure_is_not_an_answer():
    def unreachable(*_, **__):
        raise requests.ConnectionError

    assert lookup("Rivandel Voiles", get=unreachable).status == UNAVAILABLE
    assert lookup("Rivandel Voiles", get=lambda *_, **__: SimpleNamespace(status_code=500)).status == UNAVAILABLE


def test_a_refused_request_is_tried_again(monkeypatch):
    monkeypatch.setattr("crm_intake.registry.time.sleep", lambda _: None)
    answers = [
        SimpleNamespace(status_code=429),
        SimpleNamespace(status_code=200, json=lambda: {"results": [company("RIVANDEL VOILES")]}),
    ]
    assert lookup("Rivandel Voiles", get=lambda *_, **__: answers.pop(0)).status == FOUND and not answers


def test_a_name_too_short_for_the_registry_is_not_sent():
    assert lookup("AB", get=None).status == NOT_FOUND
