"""Multi-Account Email Extractor — pulls emails from Carlos's 6 IMAP accounts.

Connects to real IMAP servers, fetches emails for a given date,
parses structured fields, and writes :Email nodes directly to Neo4j.

Accounts (from Carlos's credential sheet):
  1. Cdevarona5@gmail.com           (personal)       → Google
  2. Carlos@duorecovery.com         (wellness/gym)    → Google Workspace
  3. Carlos@rpmmiami.com            (property mgmt)   → Microsoft 365
  4. Cdevarona@wininpr.com          (sportsbook)      → Google Workspace
  5. Accounting@wininpr.com         (sportsbook acct) → Google Workspace
  6. Caorlos@caobakerycafe.com      (bakery)          → Google Workspace
"""

import email
import email.header
import email.utils
import imaplib
import json
import logging
import os
from datetime import date, datetime
from dataclasses import dataclass

from graph_db import run_write_batch

logger = logging.getLogger(__name__)

# Account → LOB mapping
ACCOUNT_LOB = {
    "Cdevarona5@gmail.com":       "executive",
    "Carlos@duorecovery.com":     "fitness",
    "Carlos@rpmmiami.com":        "property",
    "Cdevarona@wininpr.com":      "sportsbook",
    "Accounting@wininpr.com":     "sportsbook",
    "Caorlos@caobakerycafe.com":  "bakery",
}

# IMAP host per domain (determined from MX records)
DOMAIN_IMAP = {
    "gmail.com":          {"host": "imap.gmail.com",          "port": 993},
    "duorecovery.com":    {"host": "imap.gmail.com",          "port": 993},
    "rpmmiami.com":       {"host": "outlook.office365.com",   "port": 993},
    "wininpr.com":        {"host": "imap.gmail.com",          "port": 993},
    "caobakerycafe.com":  {"host": "imap.gmail.com",          "port": 993},
}

# Default accounts config — overridden by IMAP_ACCOUNTS_JSON env var
DEFAULT_ACCOUNTS = [
    {"email": "Cdevarona5@gmail.com",       "password": "", "host": "imap.gmail.com",        "port": 993, "lob": "executive"},
    {"email": "Carlos@duorecovery.com",     "password": "", "host": "imap.gmail.com",        "port": 993, "lob": "fitness"},
    {"email": "Carlos@rpmmiami.com",        "password": "", "host": "outlook.office365.com", "port": 993, "lob": "property"},
    {"email": "Cdevarona@wininpr.com",      "password": "", "host": "imap.gmail.com",        "port": 993, "lob": "sportsbook"},
    {"email": "Accounting@wininpr.com",     "password": "", "host": "imap.gmail.com",        "port": 993, "lob": "sportsbook"},
    {"email": "Caorlos@caobakerycafe.com",  "password": "", "host": "imap.gmail.com",        "port": 993, "lob": "bakery"},
]


def _get_accounts() -> list[dict]:
    """Load IMAP accounts from env var, fall back to defaults."""
    accounts_json = os.environ.get("IMAP_ACCOUNTS_JSON", "")
    if accounts_json:
        return json.loads(accounts_json)
    return DEFAULT_ACCOUNTS


def _connect_imap(acct: dict) -> imaplib.IMAP4_SSL:
    """Connect and authenticate to an IMAP account."""
    conn = imaplib.IMAP4_SSL(acct["host"], acct.get("port", 993))
    conn.login(acct["email"], acct["password"])
    conn.select("INBOX")
    return conn


def _parse_message(raw: bytes, account_email: str) -> dict | None:
    """Parse raw email bytes into a structured record."""
    try:
        msg = email.message_from_bytes(raw)

        # Sender
        sender_raw = msg.get("From", "")
        _, sender_addr = email.utils.parseaddr(sender_raw)
        sender = sender_addr or sender_raw

        # Subject (decode MIME-encoded headers)
        subject = msg.get("Subject", "(no subject)")
        if subject:
            decoded = email.header.decode_header(subject)
            subject = " ".join(
                part.decode(enc or "utf-8") if isinstance(part, bytes) else part
                for part, enc in decoded
            )

        # Date
        date_str = msg.get("Date", "")
        parsed_date = (
            email.utils.parsedate_to_datetime(date_str)
            if date_str
            else datetime.utcnow()
        )

        # Body preview (first 500 chars of plain text)
        body_preview = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_preview = payload.decode("utf-8", errors="replace")[:500]
                        break
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                body_preview = payload.decode("utf-8", errors="replace")[:500]

        # Attachments
        attachment_names = []
        if msg.is_multipart():
            for part in msg.walk():
                filename = part.get_filename()
                if filename:
                    attachment_names.append(filename)

        message_id = msg.get("Message-ID", f"unknown-{hash(raw) % 100000}")
        ts = parsed_date.strftime("%Y%m%d-%H%M%S")
        email_id = f"EMAIL-{ts}-{hash(message_id) % 100000:05d}"

        return {
            "email_id": email_id,
            "account": account_email,
            "sender": sender,
            "subject": subject,
            "body_preview": body_preview.replace("\n", " ").strip(),
            "date": parsed_date.isoformat(),
            "business_line": ACCOUNT_LOB.get(account_email, "executive"),
            "urgency_score": 0,
            "action_required": False,
            "status": "unresolved",
            "message_id": message_id,
            "has_attachments": len(attachment_names) > 0,
            "attachment_names": ",".join(attachment_names),
        }
    except Exception as e:
        logger.error(f"[{account_email}] Failed to parse email: {e}")
        return None


def _fetch_emails_for_account(acct: dict, target_date: date) -> tuple[list[dict], str]:
    """Connect to one IMAP account and fetch all emails for target_date.

    Returns (records, status) where status is one of:
      'ok'           — connected and fetched
      'skipped'      — no password configured
      'auth_failed'  — login rejected (likely needs App Password)
      'conn_failed'  — network/host error
      'fetch_failed' — connected but fetch errored
    """
    account_email = acct["email"]

    if not acct.get("password"):
        logger.warning(f"[{account_email}] No password configured, skipping")
        return [], "skipped"

    try:
        conn = _connect_imap(acct)
    except imaplib.IMAP4.error as e:
        err = str(e).lower()
        if "auth" in err or "login" in err or "credentials" in err or "invalid" in err:
            logger.error(
                f"[{account_email}] AUTH FAILED on {acct['host']} — "
                f"likely needs App Password. Google: myaccount.google.com/apppasswords | "
                f"Microsoft: account.live.com/proofs/AppPassword. Error: {e}"
            )
            return [], "auth_failed"
        logger.error(f"[{account_email}] IMAP error on {acct['host']}: {e}")
        return [], "conn_failed"
    except Exception as e:
        logger.error(f"[{account_email}] IMAP connection failed ({acct['host']}): {e}")
        return [], "conn_failed"

    records = []
    try:
        date_str = target_date.strftime("%d-%b-%Y")
        imap_status, data = conn.search(None, f'(SINCE "{date_str}")')

        if imap_status != "OK" or not data[0]:
            logger.info(f"[{account_email}] No emails for {target_date}")
            return [], "ok"

        uids = data[0].split()
        logger.info(f"[{account_email}] Found {len(uids)} emails since {target_date}")

        for uid in uids:
            imap_status, msg_data = conn.fetch(uid, "(RFC822)")
            if imap_status == "OK" and msg_data[0]:
                raw = msg_data[0][1]
                parsed = _parse_message(raw, account_email)
                if parsed:
                    email_date = datetime.fromisoformat(parsed["date"]).date()
                    if email_date == target_date:
                        records.append(parsed)
    except Exception as e:
        logger.error(f"[{account_email}] Fetch failed: {e}")
        return records, "fetch_failed"
    finally:
        try:
            conn.logout()
        except Exception:
            pass

    logger.info(f"[{account_email}] Extracted {len(records)} emails for {target_date}")
    return records, "ok"


def extract_emails(target_date: date, data_dir: str = None) -> dict:
    """Extract emails from all 6 IMAP accounts for a given date.

    Called by n8n email-ingest flow (every 5 min) via POST /email/extract.
    Writes :Email nodes directly to Neo4j (MERGE on email_id = deduplication).

    Returns dict with per-account status so n8n/logs show exactly what worked.
    """
    accounts = _get_accounts()

    all_records = []
    account_status = {}

    for acct in accounts:
        records, status = _fetch_emails_for_account(acct, target_date)
        account_status[acct["email"]] = {
            "status": status,
            "count": len(records),
            "lob": acct.get("lob", ACCOUNT_LOB.get(acct["email"], "unknown")),
        }
        all_records.extend(records)

    # Summary log
    ok = [e for e, s in account_status.items() if s["status"] == "ok"]
    failed = [e for e, s in account_status.items() if s["status"] in ("auth_failed", "conn_failed", "fetch_failed")]
    skipped = [e for e, s in account_status.items() if s["status"] == "skipped"]

    if failed:
        logger.warning(f"IMAP failures: {failed}")
    logger.info(f"Extract done: {len(ok)} ok, {len(failed)} failed, {len(skipped)} skipped, {len(all_records)} emails total")

    # Write to Neo4j — MERGE deduplicates by email_id
    if all_records:
        run_write_batch("""
            UNWIND $rows AS row
            MERGE (e:Email {email_id: row.email_id})
            SET e.account          = row.account,
                e.sender           = row.sender,
                e.subject          = row.subject,
                e.body_preview     = row.body_preview,
                e.date             = datetime(row.date),
                e.business_line    = row.business_line,
                e.urgency_score    = row.urgency_score,
                e.action_required  = row.action_required,
                e.status           = row.status,
                e.message_id       = row.message_id,
                e.has_attachments  = row.has_attachments,
                e.attachment_names = row.attachment_names
            MERGE (a:Account {email: row.account})
            MERGE (e)-[:RECEIVED_BY]->(a)
            MERGE (c:Contact {email: row.sender})
            MERGE (e)-[:SENT_BY]->(c)
        """, all_records)

    return {
        "total": len(all_records),
        "accounts": account_status,
    }
