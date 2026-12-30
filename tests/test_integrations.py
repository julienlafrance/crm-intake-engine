"""What can be checked of the integrations without Salesforce or Kestra."""

import runpy
from pathlib import Path
from xml.etree import ElementTree

import pytest
import yaml

from crm_intake.cli import _parser
from crm_intake.crm.base import TABLES
from crm_intake.crm.salesforce import MAPPING

ROOT = Path(__file__).resolve().parent.parent / "integrations"
FLOWS = sorted((ROOT / "kestra" / "flows").glob("*.yaml"))
SCHEMA = runpy.run_path(str(ROOT / "salesforce" / "generate_schema.py"))


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.stem)
def test_a_flow_only_calls_the_engine(path):
    """A flow triggers and shows; the decisions are in the engine, where they are tested."""
    flow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert flow["id"] == path.stem and flow["triggers"]
    for task in flow["tasks"]:
        assert "script" not in task
        for command in task["commands"]:
            program, *arguments = command.split()
            assert program == "crm-intake" and "{{" not in command  # a payload never reaches a shell
            assert _parser().parse_args(arguments).run


def test_only_one_run_applies_at_a_time():
    flow = yaml.safe_load((ROOT / "kestra" / "flows" / "apply-approved.yaml").read_text(encoding="utf-8"))
    assert flow["concurrency"] == {"limit": 1, "behavior": "QUEUE"}


def test_the_compose_file_exposes_nothing_beyond_the_machine():
    services = yaml.safe_load((ROOT / "kestra" / "compose.yaml").read_text(encoding="utf-8"))["services"]
    assert [p for s in services.values() for p in s.get("ports", [])] == ["127.0.0.1:8080:8080"]


def test_the_schema_declares_every_custom_field_of_the_client(tmp_path):
    SCHEMA["main"](tmp_path / "force-app")
    declared = {}
    for path in tmp_path.rglob("*.xml"):
        root = ElementTree.parse(path).getroot()
        if path.name.endswith(".field-meta.xml"):
            declared[path.parent.parent.name, path.name.split(".")[0]] = {e.tag.split("}")[1]: e.text for e in root}
    expected = {
        ("Activity" if api == "Task" else api, f.api_name)
        for api, fields in MAPPING.values()
        for f in fields.values()
        if f.api_name.endswith("__c")
    }
    assert set(declared) == expected
    for table, (api, fields) in MAPPING.items():
        for name in TABLES[table].unique:
            field = declared[api, fields[name].api_name]
            assert (field["unique"], field["externalId"]) == ("true", "true"), (table, name)
