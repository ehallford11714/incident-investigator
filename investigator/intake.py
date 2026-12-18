"""Ticket and email adapters. Intake never sets the DSN, executable or recipients."""

import hashlib
import imaplib
import os
import re
import ssl
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from urllib.parse import urlsplit

import httpx


def need(key):
    if not os.getenv(key):
        raise ValueError(f"Set {key} before using this source.")
    return os.environ[key]


def email_text(blob, allowed=None):
    if len(blob) > 512_000:
        raise ValueError("Email exceeds 512 KB.")
    msg = BytesParser(policy=policy.default).parsebytes(blob)
    title = str(msg.get("Subject", ""))
    if allowed is not None:
        if (
            len(msg.get_all("From", [])) != 1
            or parseaddr(str(msg["From"]))[1].casefold() not in allowed
        ):
            return None
        if not title.lower().startswith("[investigate]"):
            return None
    body = msg.get_body(preferencelist=("plain",))
    return (title + "\n" + (body.get_content() if body else "")).strip()[:1500]


def inbox():
    """Use an operator-controlled intake folder. Never mark messages as read."""
    host = need("IMAP_HOST")
    user = need("IMAP_USER")
    mailbox = need("IMAP_FOLDER")
    allowed = {
        x.strip().casefold() for x in need("IMAP_SENDERS").split(",") if x.strip()
    }
    with imaplib.IMAP4_SSL(
        host, ssl_context=ssl.create_default_context(), timeout=30
    ) as im:
        im.login(user, need("IMAP_PASSWORD"))
        if im.select(mailbox, readonly=True)[0] != "OK":
            raise ValueError("Cannot select intake mailbox.")
        validity = im.response("UIDVALIDITY")[1][0]
        status, result = im.uid(
            "search", None, '(UNSEEN SMALLER 512001 SUBJECT "[investigate]")'
        )
        if status != "OK":
            raise ValueError("Mail search failed.")
        for uid in result[0].split():
            key = hashlib.sha256(
                repr((host, user, mailbox, validity, uid)).encode()
            ).hexdigest()[:24]
            status, rows = im.uid("fetch", uid, "(BODY.PEEK[])")
            if status == "OK":
                for row in rows:
                    if isinstance(row, tuple):
                        text = email_text(row[1], allowed)
                        if text:
                            yield key, text
                        break


def rich_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(map(rich_text, value))
    if isinstance(value, dict):
        return value.get("text", "") + " " + rich_text(value.get("content", []))
    return ""


class Ticket:
    def __init__(self, provider, key, transport=None):
        if provider not in ("jira", "youtrack") or not re.fullmatch(
            r"[A-Za-z0-9_]{1,40}-[0-9]{1,18}", key
        ):
            raise ValueError("Provide an issue ID such as OPS-42.")
        self.jira = provider == "jira"
        base = need(provider.upper() + "_URL").rstrip("/")
        url = urlsplit(base)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "Use the HTTPS service root without credentials or query parameters."
            )
        token = need(provider.upper() + "_TOKEN")
        self.path = base + ("/rest/api/3/issue/" if self.jira else "/api/issues/") + key
        self.options = {
            "transport": transport,
            "trust_env": False,
            "timeout": 20,
            "follow_redirects": False,
            "headers": {"Accept": "application/json"},
        }
        if self.jira:
            self.options["auth"] = (need("JIRA_EMAIL"), token)
        else:
            self.options["headers"]["Authorization"] = "Bearer " + token

    def read(self):
        with httpx.Client(**self.options) as c:
            resp = c.get(self.path, params={"fields": "summary,description"})
            resp.raise_for_status()
            data = resp.json()
        if self.jira:
            data = data["fields"]
        return (data["summary"] + "\n" + rich_text(data.get("description")))[:1500]

    def comment(self, report):
        """Only send a compact, template-based summary on explicit CLI request."""
        p = report["primary"]
        text = (
            f"Investigation of {report['metric']} through {p['end']}. "
            f"Recorded totals changed from {p['before']['total']} to {p['after']['total']}. "
            f"Pattern {report['finding']}. {report['next_check']} No causal attribution."
        )
        if self.jira:
            payload = {
                "body": {
                    "type": "doc",
                    "version": 1,
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": text}],
                        }
                    ],
                }
            }
        else:
            payload = {"text": text}
        with httpx.Client(**self.options) as c:
            resp = c.post(
                self.path + ("/comment" if self.jira else "/comments"), json=payload
            )
            resp.raise_for_status()
