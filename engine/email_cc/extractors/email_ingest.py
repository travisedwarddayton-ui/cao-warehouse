"""Multi-Account Email Extractor — pulls emails from 7 IMAP accounts.

Currently generates mock data. Replace with IMAP extraction
once Carlos provides credentials for all 7 accounts.

Accounts:
  1. carlos@devarona.com         (primary — 24,452 unread)
  2. carlos@lapanaderia.com      (bakery ops)
  3. carlos@sportsbook-pr.com    (sportsbook ops)
  4. carlos@devaronaproperty.com  (real estate)
  5. carlos@duelfitness.com      (gym / fitness)
  6. admin@duelfitness.com        (gym admin)
  7. carlos.devarona@gmail.com   (personal / overflow)
"""

import os
import random
from datetime import date, datetime

import pandas as pd


ACCOUNTS = [
    "carlos@devarona.com",
    "carlos@lapanaderia.com",
    "carlos@sportsbook-pr.com",
    "carlos@devaronaproperty.com",
    "carlos@duelfitness.com",
    "admin@duelfitness.com",
    "carlos.devarona@gmail.com",
]

# Weighted distribution — primary account gets the most email
ACCOUNT_WEIGHTS = [0.35, 0.15, 0.12, 0.12, 0.10, 0.06, 0.10]

BUSINESS_LINES = ["bakery", "sportsbook", "property", "fitness", "duel"]

# Realistic email subjects per business line
SUBJECTS = {
    "bakery": [
        "RE: Flour order — delivery delayed until Thursday",
        "Health inspection scheduled for next week",
        "New wholesale pricing from Caribbean Distributors",
        "Staff schedule conflict — need coverage Saturday",
        "Catering order: 200 pastries for Banco Popular event",
        "Walk-in cooler repair quote attached",
        "Monthly P&L report — La Panaderia",
        "Instagram promo idea for Easter weekend",
        "Supplier invoice #4521 — past due",
        "New location lease renewal — terms attached",
    ],
    "sportsbook": [
        "ATH Movil deposit flagged — phone mismatch",
        "Weekly player activity report",
        "Compliance update: new PR Gaming Commission rules",
        "VIP player requesting higher limits",
        "System downtime scheduled Sunday 2-4am",
        "Revenue report — week ending March 10",
        "New promotional odds for MLB opening day",
        "Player complaint: withdrawal not processed",
        "Licensing renewal — documents needed by March 30",
        "Partnership inquiry from ESPN Deportes",
    ],
    "property": [
        "Tenant complaint: AC unit not working (Unit 4B)",
        "Property tax assessment — Condado building",
        "Lease agreement draft for new tenant review",
        "Insurance renewal quote — all properties",
        "Contractor bid for lobby renovation",
        "Rent collection update — 3 units past due",
        "HOA meeting minutes attached",
        "Potential buyer inquiry — Isla Verde property",
        "Plumbing emergency — 2nd floor water leak",
        "Monthly property management report",
    ],
    "fitness": [
        "Membership cancellation request — Maria Rodriguez",
        "Equipment maintenance: treadmill #7 broken",
        "Personal trainer scheduling conflict",
        "Monthly membership revenue report",
        "New class schedule proposal — Q2",
        "Member complaint: locker room cleanliness",
        "Sponsorship offer from Gatorade PR",
        "Fire safety inspection — March 20",
        "Protein supplier price increase notice",
        "Social media campaign results — February",
    ],
    "duel": [
        "Duel Fitness app update — v2.3 ready for review",
        "Challenge feature bug report from beta users",
        "Marketing budget approval needed for April",
        "Partnership proposal: local MMA gym",
        "User acquisition metrics — February report",
        "App store review response needed (1-star)",
        "Payment processing issue — Stripe webhook errors",
        "Investor update meeting — schedule confirmation",
        "New feature request: group challenges",
        "Server costs exceeding budget — AWS alert",
    ],
}

# Senders per business line
SENDERS = {
    "bakery": [
        "maria.kitchen@lapanaderia.com",
        "distribuidores.caribe@gmail.com",
        "inspector@saludpr.gov",
        "accounting@lapanaderia.com",
        "events@bancopopular.com",
    ],
    "sportsbook": [
        "ops@sportsbook-pr.com",
        "compliance@prgaming.gov",
        "support@sportsbook-pr.com",
        "vip.relations@sportsbook-pr.com",
        "partnerships@espndeportes.com",
    ],
    "property": [
        "tenant4b@gmail.com",
        "assessor@haciendapr.gov",
        "legal@devaronaproperty.com",
        "insurance@universal-ins.com",
        "maintenance@devaronaproperty.com",
    ],
    "fitness": [
        "frontdesk@duelfitness.com",
        "trainer.jose@duelfitness.com",
        "members@duelfitness.com",
        "sponsorship@gatorade.com",
        "maintenance@duelfitness.com",
    ],
    "duel": [
        "dev@duelfitness.com",
        "beta.feedback@duelfitness.com",
        "marketing@duelfitness.com",
        "investors@devarona.com",
        "aws-alerts@amazon.com",
    ],
}

# Body previews (first ~100 chars)
BODY_PREVIEWS = {
    "bakery": [
        "Hi Carlos, just got word from the driver that the flour shipment won't arrive until Thursday morning...",
        "This is to confirm your health inspection has been scheduled for March 20 at 10:00 AM...",
        "We've updated our wholesale pricing effective April 1. Please review the attached price list...",
        "Carlos, I can't make my Saturday shift. Ana said she might be able to cover but needs confirmation...",
        "We'd like to order 200 assorted pastries for our corporate event on March 28. Can you accommodate...",
    ],
    "sportsbook": [
        "Deposit ATH-20260314-0008 flagged: phone +17875559901 does not match any registered player...",
        "Weekly summary: 342 active players, $45,200 in deposits, $38,100 in withdrawals...",
        "Important: New regulations require enhanced KYC for deposits over $3,000 effective April 15...",
        "Player P005 (Luis Garcia) is requesting a credit limit increase from $5,000 to $10,000...",
        "Scheduled maintenance this Sunday from 2:00 AM to 4:00 AM. All services will be temporarily...",
    ],
    "property": [
        "Mr. De Varona, the AC in my unit has been broken for 3 days. It's unbearable. Please send...",
        "Your 2026 property tax assessment for the Condado Ave property is attached. Payment due May 1...",
        "Please review the attached lease draft for the new commercial tenant. Key terms on page 3...",
        "Your insurance policies are up for renewal. We've prepared quotes from 3 carriers...",
        "Here's the bid for the lobby renovation. Total estimate: $47,500. Timeline: 6 weeks...",
    ],
    "fitness": [
        "I'd like to cancel my membership effective April 1. My member ID is DF-2847. Please confirm...",
        "Treadmill #7 is making a grinding noise and has been taken out of service. Repair estimate...",
        "Jose and Maria both want the 6 PM Tuesday slot. We need to figure out the schedule for Q2...",
        "February revenue: $32,400 in memberships, $8,200 in personal training, $3,100 in merchandise...",
        "Proposing we add a 5:30 AM HIIT class and a Saturday yoga session. Market research shows...",
    ],
    "duel": [
        "Version 2.3 is ready for your review. Key changes: improved matchmaking, new leaderboard UI...",
        "3 beta users reported a crash when completing challenges. Stack trace and device info attached...",
        "We need your approval on the $15K April marketing budget. Breakdown: $8K social, $5K influencer...",
        "Local MMA gym 'Combate PR' wants to explore a partnership for in-app challenges. Contact is...",
        "February stats: 2,847 MAU (+12%), 45% D7 retention, $4.2 avg revenue per user...",
    ],
}


def extract_emails(target_date: date, data_dir: str) -> int:
    """Extract emails from all 7 accounts for a given date. Returns record count."""

    out_dir = os.path.join(data_dir, "emails")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{target_date}.parquet")

    # TODO: Replace with IMAP extraction for each account
    # 1. Connect to each IMAP account
    # 2. Search for emails received on target_date
    # 3. Parse: sender, subject, body_preview, attachments
    records = []
    num_emails = random.randint(55, 80)

    for i in range(num_emails):
        # Pick account weighted toward primary
        account = random.choices(ACCOUNTS, weights=ACCOUNT_WEIGHTS, k=1)[0]

        # Pick business line (correlates loosely with account)
        if account == "carlos@lapanaderia.com":
            biz = "bakery"
        elif account == "carlos@sportsbook-pr.com":
            biz = "sportsbook"
        elif account == "carlos@devaronaproperty.com":
            biz = "property"
        elif account in ("carlos@duelfitness.com", "admin@duelfitness.com"):
            biz = random.choice(["fitness", "duel"])
        else:
            biz = random.choice(BUSINESS_LINES)

        hour = random.randint(5, 23)
        minute = random.randint(0, 59)
        timestamp = datetime(
            target_date.year, target_date.month, target_date.day,
            hour, minute, random.randint(0, 59)
        )

        subject = random.choice(SUBJECTS[biz])
        sender = random.choice(SENDERS[biz])
        preview = random.choice(BODY_PREVIEWS[biz])

        records.append({
            "email_id": f"EMAIL-{target_date.strftime('%Y%m%d')}-{i+1:04d}",
            "account": account,
            "sender": sender,
            "subject": subject,
            "body_preview": preview,
            "date": timestamp.isoformat(),
            "business_line": biz,
            "urgency_score": 0,  # will be set by classification
            "action_required": False,  # will be set by classification
            "status": "unresolved",
        })

    df = pd.DataFrame(records)
    df.to_parquet(out_path, index=False)

    return len(records)
