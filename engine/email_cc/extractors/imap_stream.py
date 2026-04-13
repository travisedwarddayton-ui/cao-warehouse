"""IMAP IDLE Stream — persistent connection that writes emails to Neo4j on arrival.

Uses IMAP IDLE (RFC 2177) for push-based email delivery. Each account
gets a dedicated thread with its own IMAP connection. When a new email
arrives, it's parsed and written immediately to the warehouse.

Usage:
    # Start streaming all configured accounts
    streamer = EmailStreamer(accounts, data_dir)
    streamer.start()  # non-blocking, runs in background threads

    # Stop all streams
    streamer.stop()

Configure accounts via environment or config:
    IMAP_ACCOUNTS = [
        {"email": "carlos@devarona.com", "host": "imap.gmail.com", "port": 993, "password": "app_password"},
        ...
    ]
"""

import imaplib
import email
import email.utils
import os
import threading
import time
import logging
from datetime import datetime, date
from dataclasses import dataclass, field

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


@dataclass
class IMAPAccount:
    email: str
    host: str
    port: int
    password: str
    use_ssl: bool = True


@dataclass
class ParsedEmail:
    email_id: str
    account: str
    sender: str
    subject: str
    body_preview: str
    date: str
    message_id: str
    has_attachments: bool
    attachment_names: str  # comma-separated


class AccountStream(threading.Thread):
    """Dedicated thread per IMAP account. Holds persistent connection, uses IDLE."""

    def __init__(self, account: IMAPAccount, data_dir: str, on_email: callable = None):
        super().__init__(daemon=True)
        self.account = account
        self.data_dir = data_dir
        self.on_email = on_email
        self._stop_event = threading.Event()
        self._conn = None
        self.name = f"imap-{account.email}"

    def connect(self) -> imaplib.IMAP4_SSL | imaplib.IMAP4:
        """Establish IMAP connection."""
        if self.account.use_ssl:
            conn = imaplib.IMAP4_SSL(self.account.host, self.account.port)
        else:
            conn = imaplib.IMAP4(self.account.host, self.account.port)

        conn.login(self.account.email, self.account.password)
        conn.select("INBOX")
        logger.info(f"[{self.account.email}] Connected to {self.account.host}")
        return conn

    def parse_message(self, msg_data: bytes) -> ParsedEmail | None:
        """Parse raw email bytes into a structured record."""
        try:
            msg = email.message_from_bytes(msg_data)

            # Extract sender
            sender_raw = msg.get("From", "")
            sender_name, sender_addr = email.utils.parseaddr(sender_raw)
            sender = sender_addr or sender_raw

            # Extract subject
            subject = msg.get("Subject", "(no subject)")
            # Decode if encoded
            if subject:
                decoded_parts = email.header.decode_header(subject)
                subject = " ".join(
                    part.decode(enc or "utf-8") if isinstance(part, bytes) else part
                    for part, enc in decoded_parts
                )

            # Extract date
            date_str = msg.get("Date", "")
            parsed_date = email.utils.parsedate_to_datetime(date_str) if date_str else datetime.utcnow()

            # Extract body preview
            body_preview = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        payload = part.get_payload(decode=True)
                        if payload:
                            body_preview = payload.decode("utf-8", errors="replace")[:200]
                            break
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    body_preview = payload.decode("utf-8", errors="replace")[:200]

            # Check attachments
            attachment_names = []
            if msg.is_multipart():
                for part in msg.walk():
                    filename = part.get_filename()
                    if filename:
                        attachment_names.append(filename)

            message_id = msg.get("Message-ID", f"unknown-{time.time()}")

            # Generate deterministic email_id
            ts = parsed_date.strftime("%Y%m%d-%H%M%S")
            email_id = f"EMAIL-{ts}-{hash(message_id) % 100000:05d}"

            return ParsedEmail(
                email_id=email_id,
                account=self.account.email,
                sender=sender,
                subject=subject,
                body_preview=body_preview.replace("\n", " ").strip(),
                date=parsed_date.isoformat(),
                message_id=message_id,
                has_attachments=len(attachment_names) > 0,
                attachment_names=",".join(attachment_names),
            )
        except Exception as e:
            logger.error(f"[{self.account.email}] Failed to parse email: {e}")
            return None

    def fetch_new(self, conn: imaplib.IMAP4_SSL, since_uid: str = None) -> list[ParsedEmail]:
        """Fetch new emails since last check."""
        if since_uid:
            status, data = conn.uid("search", None, f"UID {since_uid}:*")
        else:
            # First run: get today's emails
            today = date.today().strftime("%d-%b-%Y")
            status, data = conn.search(None, f'(SINCE "{today}")')

        if status != "OK" or not data[0]:
            return []

        uids = data[0].split()
        emails = []

        for uid in uids:
            if since_uid and uid == since_uid.encode():
                continue  # skip the already-seen one

            if since_uid:
                status, msg_data = conn.uid("fetch", uid, "(RFC822)")
            else:
                status, msg_data = conn.fetch(uid, "(RFC822)")

            if status == "OK" and msg_data[0]:
                raw = msg_data[0][1]
                parsed = self.parse_message(raw)
                if parsed:
                    emails.append(parsed)

        return emails

    def write_emails(self, emails: list[ParsedEmail]):
        """Write parsed emails to Neo4j. MERGE deduplicates by email_id."""
        if not emails:
            return

        records = [
            {
                "email_id":        e.email_id,
                "account":         e.account,
                "sender":          e.sender,
                "subject":         e.subject,
                "body_preview":    e.body_preview,
                "date":            e.date,
                "business_line":   ACCOUNT_LOB.get(e.account, "executive"),
                "urgency_score":   0,
                "action_required": False,
                "status":          "unresolved",
                "message_id":      e.message_id,
                "has_attachments": e.has_attachments,
                "attachment_names": e.attachment_names,
            }
            for e in emails
        ]

        run_write_batch("""
            UNWIND $rows AS row
            MERGE (em:Email {email_id: row.email_id})
            SET em.account          = row.account,
                em.sender           = row.sender,
                em.subject          = row.subject,
                em.body_preview     = row.body_preview,
                em.date             = datetime(row.date),
                em.business_line    = row.business_line,
                em.urgency_score    = row.urgency_score,
                em.action_required  = row.action_required,
                em.status           = row.status,
                em.message_id       = row.message_id,
                em.has_attachments  = row.has_attachments,
                em.attachment_names = row.attachment_names
            MERGE (a:Account {email: row.account})
            MERGE (em)-[:RECEIVED_BY]->(a)
            MERGE (c:Contact {email: row.sender})
            MERGE (em)-[:SENT_BY]->(c)
        """, records)

        logger.info(f"[{self.account.email}] Wrote {len(emails)} emails to Neo4j")

    def idle_loop(self, conn):
        """IMAP IDLE loop — waits for server push notifications."""
        last_uid = None

        while not self._stop_event.is_set():
            try:
                # Enter IDLE mode
                tag = conn._new_tag().decode()
                conn.send(f"{tag} IDLE\r\n".encode())

                # Wait for response (up to 29 min — RFC says max 29 min)
                response = conn.readline()

                if b"+" not in response:
                    logger.warning(f"[{self.account.email}] IDLE not accepted: {response}")
                    time.sleep(30)
                    continue

                # Wait for EXISTS notification or timeout
                conn.sock.settimeout(28 * 60)  # 28 min timeout
                try:
                    while not self._stop_event.is_set():
                        line = conn.readline()
                        if b"EXISTS" in line:
                            logger.info(f"[{self.account.email}] New email notification")
                            break
                        if b"BYE" in line:
                            raise ConnectionError("Server sent BYE")
                except (TimeoutError, OSError):
                    pass  # normal timeout, re-enter IDLE

                # Exit IDLE
                conn.send(b"DONE\r\n")
                # Read the tagged response
                conn.readline()

                # Fetch new emails
                new_emails = self.fetch_new(conn, last_uid)
                if new_emails:
                    self.write_emails(new_emails)
                    if self.on_email:
                        for e in new_emails:
                            self.on_email(e)

            except (ConnectionError, OSError, imaplib.IMAP4.abort) as e:
                logger.warning(f"[{self.account.email}] Connection lost: {e}. Reconnecting...")
                time.sleep(5)
                try:
                    conn = self.connect()
                except Exception as e2:
                    logger.error(f"[{self.account.email}] Reconnect failed: {e2}")
                    time.sleep(30)

    def poll_loop(self, conn):
        """Fallback polling loop if IDLE is not supported."""
        while not self._stop_event.is_set():
            try:
                new_emails = self.fetch_new(conn)
                if new_emails:
                    self.write_emails(new_emails)
                    if self.on_email:
                        for e in new_emails:
                            self.on_email(e)
                self._stop_event.wait(60)  # poll every 60s
            except (ConnectionError, OSError, imaplib.IMAP4.abort) as e:
                logger.warning(f"[{self.account.email}] Connection lost: {e}. Reconnecting...")
                time.sleep(5)
                try:
                    conn = self.connect()
                except Exception as e2:
                    logger.error(f"[{self.account.email}] Reconnect failed: {e2}")
                    time.sleep(30)

    def run(self):
        """Main thread entry point."""
        logger.info(f"[{self.account.email}] Starting stream...")
        try:
            conn = self.connect()
        except Exception as e:
            logger.error(f"[{self.account.email}] Initial connection failed: {e}")
            return

        # Check if server supports IDLE
        capabilities = conn.capabilities
        if b"IDLE" in capabilities:
            logger.info(f"[{self.account.email}] Using IMAP IDLE (push)")
            self.idle_loop(conn)
        else:
            logger.info(f"[{self.account.email}] IDLE not supported, falling back to polling")
            self.poll_loop(conn)

    def stop(self):
        """Signal the thread to stop."""
        self._stop_event.set()


class EmailStreamer:
    """Manages IMAP IDLE streams for multiple accounts."""

    def __init__(self, accounts: list[dict], data_dir: str, on_email: callable = None):
        """
        accounts: list of dicts with keys: email, host, port, password, use_ssl (optional)
        data_dir: path to email LOB data directory
        on_email: optional callback when new email arrives
        """
        self.data_dir = data_dir
        self.on_email = on_email
        self.streams: list[AccountStream] = []

        for acct in accounts:
            imap_acct = IMAPAccount(
                email=acct["email"],
                host=acct["host"],
                port=acct.get("port", 993),
                password=acct["password"],
                use_ssl=acct.get("use_ssl", True),
            )
            stream = AccountStream(imap_acct, data_dir, on_email)
            self.streams.append(stream)

    def start(self):
        """Start all account streams (non-blocking)."""
        for stream in self.streams:
            stream.start()
            logger.info(f"Started stream for {stream.account.email}")

    def stop(self):
        """Stop all account streams."""
        for stream in self.streams:
            stream.stop()
        for stream in self.streams:
            stream.join(timeout=5)
        logger.info("All streams stopped")

    def status(self) -> list[dict]:
        """Return status of all streams."""
        return [
            {
                "account": s.account.email,
                "alive": s.is_alive(),
                "host": s.account.host,
            }
            for s in self.streams
        ]
