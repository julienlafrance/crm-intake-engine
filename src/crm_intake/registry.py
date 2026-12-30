"""Does a company the CRM does not know exist? One search in the French public company registry.

API "Recherche d'entreprises" (https://recherche-entreprises.api.gouv.fr): open, no key, 7 requests per second.
A company is proposed for creation only if the registry holds exactly one active company that bears that exact
name, has at least ten employees and is not a property-holding company (SCI). Homonyms are common: a missed
company can still be created by hand, a wrong homonym would be worse. The model has no say in this.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

from .resolution import normalize_name

API = "https://recherche-entreprises.api.gouv.fr/search"
PAGE = "https://annuaire-entreprises.data.gouv.fr/entreprise/"
TIMEOUT = 15
PAUSE = 0.2  # five requests per second at most
PROPERTY_HOLDING = "6540"  # legal form code of an SCI
WORKFORCE = {
    "11": "10-19 employees",
    "12": "20-49 employees",
    "21": "50-99 employees",
    "22": "100-199 employees",
    "31": "200-249 employees",
    "32": "250-499 employees",
    "41": "500-999 employees",
    "42": "1,000-1,999 employees",
    "51": "2,000-4,999 employees",
    "52": "5,000-9,999 employees",
    "53": "10,000 employees or more",
}

FOUND, NOT_FOUND, HOMONYMS, UNAVAILABLE = "found", "not_found", "homonyms", "unavailable"


@dataclass(frozen=True)
class Lookup:
    name: str
    status: str
    entry: dict | None = None  # the one company: number, name, city, postal_code, activity, workforce, url
    exact: int = 0  # active companies with exactly that name, whatever their size
    kept: int = 0  # among them, those that pass the criterion

    def reason(self) -> str:
        """Why no creation is proposed."""
        if self.status == UNAVAILABLE:
            return "company registry unreachable, creation not proposed"
        if self.status == HOMONYMS:
            return f"{self.kept} active companies of that name in the registry, creation not proposed"
        if self.exact:
            return "no company of that name with ten employees or more in the registry, creation not proposed"
        return "no active company of that name in the registry, creation not proposed"

    def summary(self) -> str:
        entry = self.entry or {}
        return (
            f"registry number {entry.get('number')}, {entry.get('name')}, {entry.get('city') or 'city unknown'}, "
            f"{entry.get('workforce') or 'workforce unknown'}"
        )


def select(name: str, results: list[dict]) -> Lookup:
    """Apply the criterion to the registry's answer."""
    key = normalize_name(name)
    exact = [r for r in results if r.get("etat_administratif") == "A" and key in _names(r)]
    kept = [
        r
        for r in exact
        if r.get("tranche_effectif_salarie") in WORKFORCE and r.get("nature_juridique") != PROPERTY_HOLDING
    ]
    if len(kept) != 1:
        return Lookup(name, HOMONYMS if kept else NOT_FOUND, exact=len(exact), kept=len(kept))
    company = kept[0]
    head_office = company.get("siege") or {}
    entry = {
        "number": company["siren"],
        "name": company.get("nom_raison_sociale") or company.get("nom_complet"),
        "city": head_office.get("libelle_commune"),
        "postal_code": head_office.get("code_postal"),
        "activity": company.get("activite_principale"),
        "workforce": WORKFORCE[company["tranche_effectif_salarie"]],
        "url": PAGE + company["siren"],
    }
    return Lookup(name, FOUND, entry, exact=len(exact), kept=1)


def _names(result: dict) -> set[str]:
    return {normalize_name(result.get(f) or "") for f in ("nom_complet", "nom_raison_sociale", "sigle")} - {""}


def lookup(name: str, get: Callable = requests.get) -> Lookup:
    """Search the registry. A network failure or a refusal is UNAVAILABLE: the intake goes on without it."""
    if len(normalize_name(name)) < 3:  # the API refuses shorter queries
        return Lookup(name, NOT_FOUND)
    for attempt in range(3):
        try:
            response = get(API, params={"q": name, "per_page": 25, "etat_administratif": "A"}, timeout=TIMEOUT)
        except requests.RequestException:
            return Lookup(name, UNAVAILABLE)
        if response.status_code == 429 and attempt < 2:
            time.sleep(1.0)
            continue
        if response.status_code != 200:
            return Lookup(name, UNAVAILABLE)
        time.sleep(PAUSE)
        return select(name, response.json().get("results") or [])
    return Lookup(name, UNAVAILABLE)
