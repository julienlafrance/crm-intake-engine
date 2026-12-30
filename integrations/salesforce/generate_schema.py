"""Write the Salesforce metadata the client needs (DX source format) from the client's own mapping.

    python integrations/salesforce/generate_schema.py [output folder]

Three custom objects, the custom fields of the standard ones, two validation rules and a permission set. Unique
keys are external ids, so Salesforce refuses the duplicates the engine is designed never to write.
"""

from __future__ import annotations

import sys
from pathlib import Path
from xml.sax.saxutils import escape

from crm_intake.crm.base import TABLES
from crm_intake.crm.salesforce import MAPPING
from crm_intake.planning.wording import ACTION_LABELS, STAGE_LABELS, SUBTYPE_LABELS

NAMESPACE = 'xmlns="http://soap.sforce.com/2006/04/metadata"'
LABELS = {
    "Fact__c": ("Fact", "Facts"),
    "Proposal__c": ("Proposal", "Proposals"),
    "Processed_source__c": ("Processed source", "Processed sources"),
    "Team_member__c": ("Team member", "Team members"),
}
KINDS = ("link_note", "create_account", "create_contact", "create_task", "change_stage", "update_field")
FACT_TYPES = ("mandate", "competitor", "figure", "ownership", "process", "rumour", "market", "other")
CHOICES = {
    ("account", "kind"): ("prospect", "partner"),
    ("account", "subtype"): tuple(SUBTYPE_LABELS),
    ("account", "stage"): tuple(STAGE_LABELS),
    ("account", "process"): ("primary", "secondary", "tertiary"),
    ("contact", "rank"): ("A", "B", "C"),
    ("contact", "coverage"): ("reminder_due", "already_planned", "reminder_open"),
    ("fact", "type"): FACT_TYPES,
    ("fact", "classification"): ("internal", "sensitive"),
    ("task", "kind"): (*ACTION_LABELS, "reminder", "mail"),
    ("proposal", "kind"): KINDS,
    ("proposal", "status"): ("pending", "approved", "rejected", "applied", "error", "obsolete"),
    ("proposal", "level"): ("verified", "uncertain", "new"),
    ("source", "origin"): ("call", "note", "mail"),
}
LOOKUPS = {"account_id": "Account", "contact_id": "Contact", "owner_id": "Team_member__c"}
DATES = {"date", "last_confirmed", "last_contact", "coverage_date", "anchor"}
LONG_TEXTS = {"plan": 131_072, "extraction": 131_072, "checks": 4_000, "result": 4_000}
RICH_TEXTS = {("proposal", "text"), ("proposal", "quote"), ("fact", "quote")}


def main(output: Path) -> None:
    root = output / "main" / "default"
    for api_name, (label, plural) in LABELS.items():
        _write(root / "objects" / api_name / f"{api_name}.object-meta.xml", _object(api_name, label, plural))
    permissions = []
    for table, name, api_object, api_name in custom_fields():
        holder = "Activity" if api_object == "Task" else api_object  # tasks take their custom fields from Activity
        path = root / "objects" / holder / "fields" / f"{api_name}.field-meta.xml"
        _write(path, _field(table, name, api_name))
        permissions.append(f"{api_object}.{api_name}")
    for rule, (description, formula) in RULES.items():
        path = root / "objects" / "Proposal__c" / "validationRules" / f"{rule}.validationRule-meta.xml"
        _write(path, _validation_rule(rule, description, formula))
    _write(root / "permissionsets" / "CRM_intake.permissionset-meta.xml", _permission_set(permissions))
    project = '{"packageDirectories": [{"path": "force-app", "default": true}], "sourceApiVersion": "67.0"}\n'
    (output.parent / "sfdx-project.json").write_text(project, encoding="utf-8")


def custom_fields() -> list[tuple[str, str, str, str]]:
    """(table, engine name, Salesforce object, Salesforce field) of every custom field of the mapping."""
    return [
        (table, name, api_object, field.api_name)
        for table, (api_object, fields) in MAPPING.items()
        for name, field in fields.items()
        if field.api_name.endswith("__c")
    ]


RULES = {
    "Applied_is_final": (
        "An applied proposal keeps its status.",
        "AND(NOT(ISNEW()), ISCHANGED(Status__c), ISPICKVAL(PRIORVALUE(Status__c), 'applied'))",
    ),
    "Decide_only_what_is_pending": (
        "A person approves or rejects a pending proposal, or approves again one that failed.",
        "AND(NOT(ISNEW()), ISCHANGED(Status__c), ISPICKVAL(Status__c, 'approved'), "
        "NOT(OR(ISPICKVAL(PRIORVALUE(Status__c), 'pending'), ISPICKVAL(PRIORVALUE(Status__c), 'error'))))",
    ),
}


def _write(path: Path, xml: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n{xml}\n', encoding="utf-8")


def _object(api_name: str, label: str, plural: str) -> str:
    name_type = "<type>Text</type>"
    if api_name != "Team_member__c":
        prefix = "P" if api_name == "Proposal__c" else label[0].upper()
        name_type = f"<type>AutoNumber</type><displayFormat>{prefix}-{{0000}}</displayFormat>"
    return (
        f"<CustomObject {NAMESPACE}><label>{label}</label><pluralLabel>{plural}</pluralLabel>"
        f"<nameField><label>{label}</label>{name_type}</nameField>"
        "<deploymentStatus>Deployed</deploymentStatus><sharingModel>ReadWrite</sharingModel></CustomObject>"
    )


def _field(table: str, name: str, api_name: str) -> str:
    label = name.removesuffix("_id").replace("_", " ").capitalize()
    body = _field_type(table, name)
    return f"<CustomField {NAMESPACE}><fullName>{api_name}</fullName><label>{label}</label>{body}</CustomField>"


def _field_type(table: str, name: str) -> str:
    if name in TABLES[table].unique:
        return (
            "<type>Text</type><length>255</length><externalId>true</externalId>"
            "<unique>true</unique><caseSensitive>true</caseSensitive>"
        )
    if (table, name) in CHOICES:
        values = "".join(
            f"<value><fullName>{v}</fullName><default>false</default><label>{v.replace('_', ' ')}</label></value>"
            for v in CHOICES[table, name]
        )
        definition = f"<valueSetDefinition><sorted>false</sorted>{values}</valueSetDefinition>"
        return f"<type>Picklist</type><valueSet><restricted>true</restricted>{definition}</valueSet>"
    if name in LOOKUPS:
        relation = f"{table}s_{name.removesuffix('_id')}".capitalize()
        return (
            f"<type>Lookup</type><referenceTo>{LOOKUPS[name]}</referenceTo>"
            f"<relationshipName>{relation}</relationshipName><deleteConstraint>SetNull</deleteConstraint>"
        )
    if name in DATES or name.endswith("_date"):
        return "<type>Date</type>"
    if name in ("ebitda", "capex"):
        return "<type>Currency</type><precision>18</precision><scale>0</scale>"
    if name == "version":
        return "<type>Number</type><precision>6</precision><scale>0</scale>"
    if name in LONG_TEXTS:
        return f"<type>LongTextArea</type><length>{LONG_TEXTS[name]}</length><visibleLines>5</visibleLines>"
    if (table, name) in RICH_TEXTS:
        return "<type>Html</type><length>32768</length><visibleLines>10</visibleLines>"
    if name == "source_url":
        return "<type>Url</type>"
    return "<type>Text</type><length>255</length>"


def _validation_rule(name: str, description: str, formula: str) -> str:
    return (
        f"<ValidationRule {NAMESPACE}><fullName>{name}</fullName><active>true</active>"
        f"<errorConditionFormula>{escape(formula)}</errorConditionFormula>"
        f"<errorDisplayField>Status__c</errorDisplayField><errorMessage>{escape(description)}</errorMessage>"
        "</ValidationRule>"
    )


def _permission_set(fields: list[str]) -> str:
    field_access = "".join(
        f"<fieldPermissions><editable>true</editable><field>{f}</field><readable>true</readable></fieldPermissions>"
        for f in sorted(set(fields))
    )
    object_access = "".join(
        "<objectPermissions><allowCreate>true</allowCreate><allowDelete>false</allowDelete><allowEdit>true</allowEdit>"
        f"<allowRead>true</allowRead><modifyAllRecords>false</modifyAllRecords><object>{name}</object>"
        "<viewAllRecords>true</viewAllRecords></objectPermissions>"
        for name in ("Account", "Contact", *sorted(LABELS))
    )
    return (
        f"<PermissionSet {NAMESPACE}>{field_access}<label>CRM intake</label>{object_access}"
        "<hasActivationRequired>false</hasActivationRequired></PermissionSet>"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("force-app"))
