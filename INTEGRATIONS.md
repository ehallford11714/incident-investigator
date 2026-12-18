# Connections and launch options

Work from the repository root with the virtual environment active. The operator selects the data source and the optional comment destination. Incoming text cannot change connection settings, execute SQL or send email.

## Database

Set `INCIDENT_DSN` to an existing SQLite path or a PostgreSQL URI. `INCIDENT_SCHEMA` defaults to `public`. Use a SELECT-only database role with access to approved reporting tables. Keep passwords in the operating system or PostgreSQL password file. Store service tokens in a secret manager and expose them only as process environment variables.

```powershell
$env:INCIDENT_DSN = 'postgresql://report_viewer@localhost:5432/operations'
$env:INCIDENT_SCHEMA = 'reporting'
python -m investigator catalog
python -m investigator run --question "Which metric changed last week?" --metric orders.amount --peer shipments.rows
```

Choose IDs from the catalog. Skip both overrides to let the agent select them. Use `--days 14` for adjacent 14-day windows. For local testing, the following command creates a fresh synthetic fleet file. It refuses to overwrite an existing file.

```powershell
python -c "from investigator.demo import create; create('fleet.sqlite')"
$env:INCIDENT_DSN = (Resolve-Path .\fleet.sqlite).Path
python -m investigator run --email examples/alert.eml --end 2026-06-28 --offline
```

## Jira Cloud and YouTrack

| Input | Required environment variables | Example run |
| --- | --- | --- |
| Jira Cloud | `JIRA_URL`, `JIRA_EMAIL`, `JIRA_TOKEN` | `python -m investigator run --jira OPS-42` |
| YouTrack | `YOUTRACK_URL`, `YOUTRACK_TOKEN` | `python -m investigator run --youtrack OPS-42` |

Use the HTTPS service root, including any configured YouTrack context path. Jira Cloud accepts an [account email and API token](https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/). YouTrack accepts a [permanent token](https://www.jetbrains.com/help/youtrack/devportal/authentication-with-permanent-token.html). Each command reads the issue summary and description once. The service identity must have access to that issue. The adapters do not follow redirects.

Reports stay on disk by default. Adding `--post-comment` to a ticket command sends a short summary of the measured totals and the next check to that issue. Use it only if the ticket audience can see those figures. Repeating the flag on a new run posts another comment. The full query trace stays local. No ticket or email services are required for file intake.

## Email

Supply an RFC 822 message via `--email path.eml` or pipe a message to `--email -`. The parser uses its subject and plain-text body. Keep inputs under 512 KB. The sender's address alone does not authenticate a mailbox.

For IMAP, set `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`, `IMAP_FOLDER` and `IMAP_SENDERS` (comma-separated addresses). Use a dedicated, operator-controlled folder populated by authenticated server-side routing. A From header can be spoofed. The client uses TLS, the server's default IMAP TLS port, read-only selection and non-marking fetches. Only unread messages with the subject prefix `[investigate]` and an allowed sender start investigations.

```powershell
python -m investigator run --inbox
python -m investigator run --inbox --watch 120
```

The first command processes the folder once. The second polls every two minutes until stopped. A stable hash of the mailbox identity, validity and UID identifies completed local reports. Keep the same output directory between runs and run one watcher per folder. No automatic email replies are sent.

## Adding a domain

Add Markdown playbooks in `runbooks/` or point `--runbooks` at a trusted directory. Generic analysis supports simple identifiers and uses a dated table or a single foreign-key hop. Review ambiguous clocks and aggregations with the dataset owner. Domain-specific checks belong in `investigator/diagnosis.py`. Bind them to a recognized catalog pattern in `investigator/agent.py`, and test a positive example, a negative control and a missing-evidence case.

The local model receives incident text, metric descriptions, summary statistics and selected playbooks. Use only local model tags and trusted playbooks. The optional embedding path sends search terms and retrieval documents to Ollama on loopback. Avoid including credentials in alerts or runbooks.
