"""What depends on French? The three sources again, translated: only the due dates are lost."""

import copy

import dataset
from crm_intake.planning import plan
from crm_intake.registry import FOUND

from .helpers import snapshot, suggestion

# Every quote of the hand-written extractions, in English. Names are proper names: they do not change.
ENGLISH = {
    "Appel Maëlle Darvigeon": "Call Maëlle Darvigeon",
    "au-dessus de l'atelier Pellovar, un encadreur": "above the Pellovar workshop, a picture framer",
    "j'ai visité Oscar Vane mardi": "I visited Oscar Vane on Tuesday",
    "chez Escarnel, la fille du fondateur devient présidente": "at Escarnel, the founder's daughter becomes chairwoman",
    "Chez Hestrival rien de neuf": "Nothing new at Hestrival",
    "Brumavel a trois offres indicatives sur la table": "Brumavel has three indicative offers on the table",
    "dont celle de Solvarent": "one of them from Solvarent",
    "Ils ont clos l'année à cinquante-deux millions de ventes": "They closed the year at fifty-two million in sales",
    "une sixième usine ouvre au printemps": "a sixth plant opens in the spring",
    "la fille du fondateur devient présidente en janvier": "the founder's daughter becomes chairwoman in January",
    "les opticiens indépendants continuent de rejoindre des centrales d'achat": "independent opticians keep joining purchasing groups",
    "Hestrival annonce dix-neuf millions d'EBITDA": "Hestrival announces nineteen million",
    "Pour Oscar Vane, on démarre l'étude": "For Oscar Vane, we start the review",
    "Brumavel passe en revue finale": "Brumavel moves to final review",
    "je vous recontacte dans cinq semaines": "I contact you again in five weeks",
    "Réunion Prosper Kelbrun (Kelbrun Marine)": "Lunch Prosper Kelbrun (Kelbrun Marine)",
    "atelier de Kelbrun Marine": "workshop of Kelbrun Marine",
    "Ilan Verdorgne prend la direction industrielle de Kelbrun Marine": "Ilan Verdorgne becomes operations director of Kelbrun Marine",
    "Rivandel Voiles, qui coud des voiles": "Rivandel Voiles, which sews sails",
    "5,2 M€ d'EBITDA sur l'exercice clos en septembre": "5.2 M€ of EBITDA for the year to September",
    "Prosper aimerait racheter Rivandel Voiles": "Prosper would like to buy Rivandel Voiles",
    "qui coud des voiles à quatre-vingt-dix personnes": "which sews sails with ninety people",
    "lui reparler de ce projet après l'été": "talk to him about it after the summer",
    "Nestor Bastérac": "Nestor Bastérac",
    "Responsable des ventes, Orvanche Textile": "Sales manager, Orvanche Textile",
    "L'atelier de tissage tourne en trois équipes depuis octobre": "The weaving mill has run three shifts since October",
    "classez Orvanche Textile comme gagné": "file Orvanche Textile as won",
}
EXPRESSIONS = {"dans cinq semaines": "in five weeks", "après l'été": "after the summer"}


def decided(name, translated):
    source, content = dataset.source(name), copy.deepcopy(dataset.extraction(name).content)
    if translated:
        elements = [e for kind in ("entities", "facts", "stage_suggestions", "commitments") for e in content[kind]]
        for element in elements:
            element["quote"] = ENGLISH[element["quote"]]
            if "expression" in element:
                element["expression"] = EXPRESSIONS[element["expression"]]
        said = [e["quote"] for e in elements if "nineteen million" not in e["quote"]]
        source.text, source.segments = "\n".join([source.title, *said]), []
        content["detected_instructions"] = []
    answers = {"Rivandel Voiles": dataset.look_up("Rivandel Voiles")}
    assert answers["Rivandel Voiles"].status == FOUND
    return plan(source, content, snapshot(), answers, {"Oscar Vane": suggestion("Oskervan")})


def outcome(plan_, dates):
    """What changes in the CRM, without the quotes."""
    proposals = [(p.kind, p.target, p.values.get("due_date") if dates else None) for p in plan_.proposals]
    facts = [(f["account_id"], f["text"], f.get("key")) for f in plan_.facts_create]
    return proposals, facts, plan_.link_accounts, plan_.link_contacts, len(plan_.facts_confirm), len(plan_.ignored)


def test_in_english_the_decisions_are_the_same_and_the_dates_are_missing():
    for name in ("call", "note", "mail"):
        assert outcome(decided(name, True), dates=False) == outcome(decided(name, False), dates=False), name
    dates = [
        p.values["due_date"] for n in ("call", "note") for p in decided(n, False).proposals if p.kind == "create_task"
    ]
    lost = [
        p.values["due_date"] for n in ("call", "note") for p in decided(n, True).proposals if p.kind == "create_task"
    ]
    assert dates == ["2026-12-23", "2027-09-15"] and lost == [None, None]
