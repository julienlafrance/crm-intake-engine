# Integrations

Neither integration is covered by the demo. What was checked here is said below; nothing in this folder was
deployed for this repository.

## Salesforce

`src/crm_intake/crm/salesforce.py` implements the CRM interface on the REST API. The custom fields it expects are
generated from the same mapping:

```bash
uv run python integrations/salesforce/generate_schema.py   # writes integrations/salesforce/force-app/
```

Checked by the tests: the client passes the same contract tests as the CRM in memory, against a fake org that
reproduces its REST calls and unique fields; the metadata is well-formed XML and declares every custom field of the
mapping. Not checked: a deployment to a real org, page layouts, permissions beyond the one permission set.

## Kestra

Three flows in `kestra/flows/`: process a recorded call posted to a webhook, apply the approved proposals one run at a
time, and run the coverage rule every Monday. Nothing here brings notes or mails to the engine: `crm-intake process`
reads them from a file or a variable. A flow triggers a `crm-intake` command and nothing else: the tests refuse an
inline script. `kestra/compose.yaml` starts Kestra and its database; `kestra/Dockerfile` builds the image the tasks run
in (`docker build -t crm-intake:local -f integrations/kestra/Dockerfile .`).

Checked by the tests: the files parse, and every command exists in the command line. Not checked: a run in Kestra,
the image build.
