import pytest

from crm_intake.keys import fact_key, proposal_key, round_significant


@pytest.mark.parametrize("value, expected", [(19_600_000, 20_000_000), (12_400_000, 12_000_000), (0.456, 0.46), (0, 0)])
def test_round_significant(value, expected):
    assert round_significant(value) == pytest.approx(expected)


def test_two_wordings_of_a_fact_share_one_key():
    assert fact_key("mandate", "Tirovane", "Quenby Harcourt") == "mandate|tirovane|quenby harcourt"
    assert fact_key("mandate", "TIROVANE SAS", "Quenby Harcourt") == fact_key("mandate", "Tirovane", "Quenby Harcourt")
    close = {fact_key("figure", "Tirovane", indicator="ebitda", value=v) for v in (11_800_000, 12_000_000, 12.4e6)}
    assert close == {"figure|tirovane|ebitda|12000000"}


def test_different_facts_have_different_keys():
    figures = [("ebitda", 12e6), ("ebitda", 14e6), ("revenue", 12e6)]
    assert len({fact_key("figure", "Tirovane", indicator=i, value=v) for i, v in figures}) == 3
    assert fact_key("mandate", "Tirovane", "QVN") != fact_key("competitor", "Tirovane", "QVN")


@pytest.mark.parametrize(
    "fields", [{"fact_type": "figure", "value": 12e6}, {"fact_type": "figure", "indicator": "ebitda"}]
)
def test_an_incomplete_figure_has_no_key(fields):
    with pytest.raises(ValueError):
        fact_key(account="Tirovane", **fields)


def test_a_mandate_needs_a_bank_and_a_rumour_has_no_key():
    with pytest.raises(ValueError):
        fact_key("mandate", "Tirovane")
    assert fact_key("rumour", "Tirovane") is None


def test_proposal_key():
    assert proposal_key("call:1", "change_stage", "tirovane") == "call:1|change_stage|tirovane"
