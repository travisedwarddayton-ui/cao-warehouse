-- ============================================================================
-- CAO HOLDINGS — MASTER DATA WAREHOUSE SCHEMA
-- ============================================================================
-- DuckDB persistent schema with constraint metadata and column annotations.
-- Constraints (PK/FK) are metadata-only in DuckDB (not enforced at write time).
-- The Neo4j graph agent reads information_schema to discover relationships.
-- Column comments describe business meaning for LLM semantic analysis.
-- ============================================================================

-- ============================================================================
-- BAKERY CHAIN (~20 Stores)
-- Business: POS reconciliation, Uber Eats settlement, lease tracking
-- Systems: POS terminal, Restaurant 365, Uber Eats Merchant, Bank
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS bakery;

CREATE TABLE IF NOT EXISTS bakery.stores (
    store_id        VARCHAR PRIMARY KEY,
    name            VARCHAR NOT NULL,
    address         VARCHAR,
    region          VARCHAR,
    active          BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE bakery.stores IS 'Master list of ~20 bakery store locations. Central entity for all bakery operations.';
COMMENT ON COLUMN bakery.stores.store_id IS 'Unique store identifier (e.g., store_01 to store_20). Used as FK across all bakery tables.';
COMMENT ON COLUMN bakery.stores.name IS 'Store display name.';
COMMENT ON COLUMN bakery.stores.address IS 'Physical street address of the store.';
COMMENT ON COLUMN bakery.stores.region IS 'Geographic region or district grouping.';

CREATE TABLE IF NOT EXISTS bakery.pos_daily (
    store_id            VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    date                DATE NOT NULL,
    gross_sales         DECIMAL(12,2),
    uber_gross_sales    DECIMAL(12,2),
    transaction_count   INTEGER,
    PRIMARY KEY (store_id, date)
);
COMMENT ON TABLE bakery.pos_daily IS 'Daily POS sales summary per store. Source of truth for in-store revenue. Reconciled against R365 imports.';
COMMENT ON COLUMN bakery.pos_daily.store_id IS 'FK to bakery.stores. Which store generated these sales.';
COMMENT ON COLUMN bakery.pos_daily.date IS 'Business date for the sales summary.';
COMMENT ON COLUMN bakery.pos_daily.gross_sales IS 'Total gross sales from POS terminal for the day. Includes all payment types.';
COMMENT ON COLUMN bakery.pos_daily.uber_gross_sales IS 'Portion of gross_sales attributed to Uber Eats orders. Should reconcile with bakery.uber_eats.gross.';
COMMENT ON COLUMN bakery.pos_daily.transaction_count IS 'Number of individual POS transactions for the day.';

CREATE TABLE IF NOT EXISTS bakery.r365_imports (
    store_id            VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    date                DATE NOT NULL,
    imported_net_sales  DECIMAL(12,2),
    import_status       VARCHAR DEFAULT 'pending_approval',
    PRIMARY KEY (store_id, date)
);
COMMENT ON TABLE bakery.r365_imports IS 'Restaurant 365 daily import records. Must match POS within threshold for auto-approval. ~90% match exactly, ~10% have variance.';
COMMENT ON COLUMN bakery.r365_imports.store_id IS 'FK to bakery.stores. Store this import belongs to.';
COMMENT ON COLUMN bakery.r365_imports.date IS 'Import date. Composite PK with store_id.';
COMMENT ON COLUMN bakery.r365_imports.imported_net_sales IS 'Net sales figure imported from R365. RECONCILIATION DEPENDENCY: should equal bakery.pos_daily.gross_sales within threshold.';
COMMENT ON COLUMN bakery.r365_imports.import_status IS 'Approval status: pending_approval (default), approved, flagged. Set by reconciliation engine.';

CREATE TABLE IF NOT EXISTS bakery.uber_eats (
    store_id    VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    date        DATE NOT NULL,
    gross       DECIMAL(12,2),
    commission  DECIMAL(12,2),
    ads         DECIMAL(12,2),
    marketing   DECIMAL(12,2),
    net         DECIMAL(12,2),
    PRIMARY KEY (store_id, date)
);
COMMENT ON TABLE bakery.uber_eats IS 'Uber Eats daily breakdown per store. Gross minus deductions equals net settlement. VALIDATION: net = gross - commission - ads - marketing.';
COMMENT ON COLUMN bakery.uber_eats.store_id IS 'FK to bakery.stores.';
COMMENT ON COLUMN bakery.uber_eats.date IS 'Settlement date.';
COMMENT ON COLUMN bakery.uber_eats.gross IS 'Gross Uber Eats sales. RECONCILIATION DEPENDENCY: should match bakery.pos_daily.uber_gross_sales.';
COMMENT ON COLUMN bakery.uber_eats.commission IS 'Uber commission deduction (~15% of gross).';
COMMENT ON COLUMN bakery.uber_eats.ads IS 'Uber Ads cost deduction (2-8% of gross).';
COMMENT ON COLUMN bakery.uber_eats.marketing IS 'Uber marketing cost deduction (1-5% of gross).';
COMMENT ON COLUMN bakery.uber_eats.net IS 'Net settlement amount. DERIVED: gross - commission - ads - marketing. Should match bank deposit.';

CREATE TABLE IF NOT EXISTS bakery.bank_deposits (
    store_id        VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    date            DATE NOT NULL,
    deposit_amount  DECIMAL(12,2),
    source          VARCHAR NOT NULL,
    PRIMARY KEY (store_id, date, source)
);
COMMENT ON TABLE bakery.bank_deposits IS 'Actual bank deposits per store. Used to verify Uber Eats net settlement matches what was actually deposited.';
COMMENT ON COLUMN bakery.bank_deposits.store_id IS 'FK to bakery.stores.';
COMMENT ON COLUMN bakery.bank_deposits.date IS 'Deposit date.';
COMMENT ON COLUMN bakery.bank_deposits.deposit_amount IS 'Actual amount deposited. RECONCILIATION DEPENDENCY: should match bakery.uber_eats.net for uber_eats source.';
COMMENT ON COLUMN bakery.bank_deposits.source IS 'Deposit source identifier (e.g., uber_eats, square, cash).';

CREATE TABLE IF NOT EXISTS bakery.pos_r365_reconciliation (
    store_id        VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    target_date     DATE NOT NULL,
    pos_net_sales   DECIMAL(12,2),
    r365_imported   DECIMAL(12,2),
    delta           DECIMAL(12,2),
    status          VARCHAR NOT NULL,
    PRIMARY KEY (store_id, target_date)
);
COMMENT ON TABLE bakery.pos_r365_reconciliation IS 'Daily reconciliation result: POS vs R365 comparison. Status is approved (delta within threshold) or flagged (anomaly for Amy to review).';
COMMENT ON COLUMN bakery.pos_r365_reconciliation.delta IS 'Difference: pos_net_sales - r365_imported. Non-zero delta triggers investigation.';
COMMENT ON COLUMN bakery.pos_r365_reconciliation.status IS 'approved = auto-matched within threshold. flagged = Amy must review. ALERT TRIGGER.';

CREATE TABLE IF NOT EXISTS bakery.uber_journal_entries (
    store_id                    VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    target_date                 DATE NOT NULL,
    uber_gross                  DECIMAL(12,2),
    commission                  DECIMAL(12,2),
    ads                         DECIMAL(12,2),
    marketing                   DECIMAL(12,2),
    uber_net                    DECIMAL(12,2),
    debit_uber_receivable       DECIMAL(12,2),
    credit_commission_expense   DECIMAL(12,2),
    credit_ads_expense          DECIMAL(12,2),
    credit_marketing_expense    DECIMAL(12,2),
    credit_cash                 DECIMAL(12,2),
    PRIMARY KEY (store_id, target_date)
);
COMMENT ON TABLE bakery.uber_journal_entries IS 'Generated R365 journal entries for Uber Eats settlements. Double-entry accounting: debit receivable = gross, credits = commission + ads + marketing + cash(net).';
COMMENT ON COLUMN bakery.uber_journal_entries.debit_uber_receivable IS 'Debit side: Uber Receivable account = gross amount.';
COMMENT ON COLUMN bakery.uber_journal_entries.credit_cash IS 'Credit side: Cash account = net settlement amount.';

CREATE TABLE IF NOT EXISTS bakery.leases (
    lease_id        VARCHAR PRIMARY KEY,
    store_id        VARCHAR NOT NULL REFERENCES bakery.stores(store_id),
    landlord        VARCHAR,
    address         VARCHAR,
    lease_start     DATE,
    lease_end       DATE NOT NULL,
    notice_days     INTEGER DEFAULT 90,
    monthly_rent    DECIMAL(10,2),
    status          VARCHAR DEFAULT 'active'
);
COMMENT ON TABLE bakery.leases IS 'Bakery store leases. CRITICAL RISK: missed notification deadline = $50K-$150K+ relocation cost. Milestone alerts at 180d, 90d, and notification deadline.';
COMMENT ON COLUMN bakery.leases.store_id IS 'FK to bakery.stores. Which store this lease covers.';
COMMENT ON COLUMN bakery.leases.lease_end IS 'Lease expiration date. ALERT TRIGGER: agent monitors days until expiration.';
COMMENT ON COLUMN bakery.leases.notice_days IS 'Days before lease_end that landlord must be notified. Default 90. ALERT TRIGGER: lease_end minus notice_days = deadline.';
COMMENT ON COLUMN bakery.leases.status IS 'active, expiring_soon, expired, renewed.';

-- ============================================================================
-- PROPERTY MANAGEMENT
-- Business: Rent collection, lease renewals, tenant tracking
-- Systems: Buildium (pending intake form)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS property;

CREATE TABLE IF NOT EXISTS property.properties (
    property_id     VARCHAR PRIMARY KEY,
    address         VARCHAR NOT NULL,
    owner           VARCHAR,
    unit_number     VARCHAR,
    snapshot_date   DATE
);
COMMENT ON TABLE property.properties IS 'Managed rental properties. Source: Buildium API (pending intake form credentials).';
COMMENT ON COLUMN property.properties.property_id IS 'Unique property identifier (e.g., PROP-001). PK referenced by tenants and payments.';
COMMENT ON COLUMN property.properties.owner IS 'Property owner name. Used in escalation alerts.';

CREATE TABLE IF NOT EXISTS property.tenants (
    tenant_id       VARCHAR PRIMARY KEY,
    property_id     VARCHAR NOT NULL REFERENCES property.properties(property_id),
    name            VARCHAR NOT NULL,
    phone           VARCHAR,
    email           VARCHAR,
    lease_start     DATE,
    lease_end       DATE,
    snapshot_date   DATE
);
COMMENT ON TABLE property.tenants IS 'Active tenants linked to properties. Used for rent tracking and communication escalation.';
COMMENT ON COLUMN property.tenants.tenant_id IS 'Unique tenant identifier (e.g., T001). PK referenced by rent_payments.';
COMMENT ON COLUMN property.tenants.property_id IS 'FK to property.properties. Which property this tenant occupies.';
COMMENT ON COLUMN property.tenants.lease_end IS 'Tenant lease expiration. ALERT TRIGGER: renewal outreach needed before expiration.';
COMMENT ON COLUMN property.tenants.phone IS 'Tenant phone. Used for SMS escalation when rent is late.';
COMMENT ON COLUMN property.tenants.email IS 'Tenant email. Used for email reminders and notices.';

CREATE TABLE IF NOT EXISTS property.rent_payments (
    tenant_id       VARCHAR NOT NULL REFERENCES property.tenants(tenant_id),
    property_id     VARCHAR NOT NULL REFERENCES property.properties(property_id),
    month           VARCHAR NOT NULL,
    amount_due      DECIMAL(10,2) NOT NULL,
    amount_paid     DECIMAL(10,2) DEFAULT 0,
    date_paid       DATE,
    days_late       INTEGER DEFAULT 0,
    PRIMARY KEY (tenant_id, property_id, month)
);
COMMENT ON TABLE property.rent_payments IS 'Monthly rent payment records. Tracks amount due vs paid, late days. Feeds escalation alert engine.';
COMMENT ON COLUMN property.rent_payments.month IS 'Year-month (YYYY-MM). Part of composite PK.';
COMMENT ON COLUMN property.rent_payments.amount_due IS 'Rent amount owed for the month.';
COMMENT ON COLUMN property.rent_payments.amount_paid IS 'Actual amount received. ALERT TRIGGER: amount_paid < amount_due = partial or unpaid.';
COMMENT ON COLUMN property.rent_payments.days_late IS 'Days past due date. Drives escalation tiers: 3d=reminder, 5d=notify_team, 7d=3_day_notice, 14d=eviction.';

CREATE TABLE IF NOT EXISTS property.payment_alerts (
    tenant_id       VARCHAR NOT NULL REFERENCES property.tenants(tenant_id),
    property_id     VARCHAR NOT NULL REFERENCES property.properties(property_id),
    month           VARCHAR NOT NULL,
    amount_due      DECIMAL(10,2),
    amount_paid     DECIMAL(10,2),
    date_paid       DATE,
    days_late       INTEGER,
    tenant_name     VARCHAR,
    tenant_phone    VARCHAR,
    tenant_email    VARCHAR,
    address         VARCHAR,
    unit_number     VARCHAR,
    owner           VARCHAR,
    balance_owed    DECIMAL(10,2),
    alert_type      VARCHAR NOT NULL,
    channel         VARCHAR NOT NULL,
    PRIMARY KEY (tenant_id, property_id, month)
);
COMMENT ON TABLE property.payment_alerts IS 'Enriched rent delinquency alerts with tenant/property details and escalation tier. Denormalized for dashboard display.';
COMMENT ON COLUMN property.payment_alerts.alert_type IS 'Escalation tier: paid, grace_period, reminder (3d+), notify_team (5d+), 3_day_notice (7d+), eviction (14d+). ALERT TRIGGER.';
COMMENT ON COLUMN property.payment_alerts.channel IS 'Communication channel for this alert tier: none, email, email+sms, email+sms+call.';
COMMENT ON COLUMN property.payment_alerts.balance_owed IS 'Outstanding balance: amount_due - amount_paid. Displayed on dashboard.';

-- ============================================================================
-- SPORTSBOOK (Puerto Rico — Winin)
-- Business: ATH Movil deposit automation, 24/7 instant crediting
-- Systems: Sportsbook platform (IGT), ATH Movil email, Player accounts
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS sportsbook;

CREATE TABLE IF NOT EXISTS sportsbook.players (
    player_id       VARCHAR PRIMARY KEY,
    name            VARCHAR NOT NULL,
    phone           VARCHAR NOT NULL,
    email           VARCHAR,
    balance         DECIMAL(12,2) DEFAULT 0,
    status          VARCHAR DEFAULT 'active',
    snapshot_date   DATE
);
COMMENT ON TABLE sportsbook.players IS 'Registered sportsbook player accounts. Phone number is the primary validation key for ATH Movil deposits.';
COMMENT ON COLUMN sportsbook.players.player_id IS 'Unique player identifier (e.g., P001). PK.';
COMMENT ON COLUMN sportsbook.players.phone IS 'Registered phone number. VALIDATION KEY: must match deposit phone for auto-credit. Mismatch = manual review.';
COMMENT ON COLUMN sportsbook.players.balance IS 'Current account balance in USD. Updated when deposits are auto-credited.';
COMMENT ON COLUMN sportsbook.players.status IS 'active or suspended. Suspended accounts cannot receive auto-credits. VALIDATION RULE.';

CREATE TABLE IF NOT EXISTS sportsbook.deposits (
    deposit_id      VARCHAR PRIMARY KEY,
    timestamp       TIMESTAMP NOT NULL,
    depositor_name  VARCHAR,
    depositor_phone VARCHAR NOT NULL,
    amount          DECIMAL(12,2) NOT NULL,
    email_subject   VARCHAR,
    raw_parsed      BOOLEAN DEFAULT TRUE
);
COMMENT ON TABLE sportsbook.deposits IS 'Parsed ATH Movil deposit notifications from email. Each row = one deposit attempt. Validated against players by phone number.';
COMMENT ON COLUMN sportsbook.deposits.deposit_id IS 'Unique deposit ID (e.g., ATH-YYYYMMDD-####). PK.';
COMMENT ON COLUMN sportsbook.deposits.depositor_phone IS 'Phone number from ATH Movil email. VALIDATION JOIN: LEFT JOIN to sportsbook.players.phone. No match = flagged.';
COMMENT ON COLUMN sportsbook.deposits.amount IS 'Deposit amount in USD. Added to player balance on auto-credit.';
COMMENT ON COLUMN sportsbook.deposits.timestamp IS 'When the deposit email was received. Used for SLA tracking (dark hours = 11pm-9am).';

CREATE TABLE IF NOT EXISTS sportsbook.validations (
    deposit_id          VARCHAR PRIMARY KEY REFERENCES sportsbook.deposits(deposit_id),
    timestamp           TIMESTAMP,
    depositor_name      VARCHAR,
    depositor_phone     VARCHAR,
    amount              DECIMAL(12,2),
    player_id           VARCHAR REFERENCES sportsbook.players(player_id),
    account_name        VARCHAR,
    account_phone       VARCHAR,
    account_status      VARCHAR,
    current_balance     DECIMAL(12,2),
    phone_match         BOOLEAN,
    account_suspended   BOOLEAN,
    decision            VARCHAR NOT NULL,
    new_balance         DECIMAL(12,2)
);
COMMENT ON TABLE sportsbook.validations IS 'Deposit validation results. Each deposit gets a decision: auto_credit, flagged_no_match, or flagged_suspended.';
COMMENT ON COLUMN sportsbook.validations.decision IS 'auto_credit = phone matched + active account. flagged_no_match = unknown phone. flagged_suspended = account suspended. ALERT TRIGGER for flagged.';
COMMENT ON COLUMN sportsbook.validations.phone_match IS 'True if depositor_phone found in players table. False = ALERT.';
COMMENT ON COLUMN sportsbook.validations.new_balance IS 'Player balance after credit. Only set for auto_credit decisions.';

-- ============================================================================
-- FITNESS STUDIOS
-- Business: Member tracking, churn analysis, conversion dashboard
-- Systems: Gym management software (TBD from intake form)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS fitness;

CREATE TABLE IF NOT EXISTS fitness.members (
    member_id       VARCHAR PRIMARY KEY,
    name            VARCHAR NOT NULL,
    email           VARCHAR,
    phone           VARCHAR,
    plan_type       VARCHAR NOT NULL,
    monthly_rate    DECIMAL(8,2) NOT NULL,
    join_date       DATE,
    status          VARCHAR DEFAULT 'active',
    snapshot_date   DATE
);
COMMENT ON TABLE fitness.members IS 'Gym member roster with subscription details. Status drives attendance expectations and churn risk scoring.';
COMMENT ON COLUMN fitness.members.member_id IS 'Unique member identifier (e.g., M001). PK referenced by attendance and churn_risk.';
COMMENT ON COLUMN fitness.members.plan_type IS 'Subscription tier: basic ($29.99), premium ($59.99), unlimited ($89.99), class_pack ($49.99). Affects revenue impact of churn.';
COMMENT ON COLUMN fitness.members.monthly_rate IS 'Monthly subscription amount. Used to calculate revenue at risk from churn.';
COMMENT ON COLUMN fitness.members.status IS 'active, at_risk, or churned. ALERT TRIGGER: at_risk members need retention outreach.';

CREATE TABLE IF NOT EXISTS fitness.attendance (
    member_id       VARCHAR NOT NULL REFERENCES fitness.members(member_id),
    date            DATE NOT NULL,
    check_in_time   TIMESTAMP NOT NULL,
    class_type      VARCHAR,
    PRIMARY KEY (member_id, date, check_in_time)
);
COMMENT ON TABLE fitness.attendance IS 'Daily check-in records. Attendance frequency drives churn risk score. Declining visits = at_risk signal.';
COMMENT ON COLUMN fitness.attendance.member_id IS 'FK to fitness.members. Who checked in.';
COMMENT ON COLUMN fitness.attendance.class_type IS 'Type of class or activity: yoga, spinning, crossfit, pilates, boxing, open_gym, hiit, strength.';

CREATE TABLE IF NOT EXISTS fitness.first_timers (
    visitor_id      VARCHAR PRIMARY KEY,
    name            VARCHAR NOT NULL,
    date            DATE NOT NULL,
    visit_time      TIMESTAMP,
    source          VARCHAR,
    converted       BOOLEAN DEFAULT FALSE,
    conversion_date DATE
);
COMMENT ON TABLE fitness.first_timers IS 'Walk-in visitor tracking. Measures acquisition channels and conversion rate (~40% target). Not linked to members until converted.';
COMMENT ON COLUMN fitness.first_timers.source IS 'Acquisition channel: instagram, google, referral, walk_by, yelp, facebook, flyer. Used for marketing ROI.';
COMMENT ON COLUMN fitness.first_timers.converted IS 'True if visitor became a member. CROSS-TABLE: converted visitor should eventually appear in fitness.members.';
COMMENT ON COLUMN fitness.first_timers.conversion_date IS 'Date visitor signed up. Null if not converted.';

CREATE TABLE IF NOT EXISTS fitness.churn_risk (
    member_id           VARCHAR NOT NULL REFERENCES fitness.members(member_id),
    visits_this_week    INTEGER,
    visits_prior_week   INTEGER,
    trend               VARCHAR,
    risk_score          DECIMAL(3,2),
    week_ending         DATE NOT NULL,
    PRIMARY KEY (member_id, week_ending)
);
COMMENT ON TABLE fitness.churn_risk IS 'Weekly churn risk assessment per member. Compares recent vs prior attendance to calculate risk score (0.0=safe, 0.9=extreme risk).';
COMMENT ON COLUMN fitness.churn_risk.trend IS 'declining, stable, or improving. Declining + high risk_score = ALERT TRIGGER for retention outreach.';
COMMENT ON COLUMN fitness.churn_risk.risk_score IS '0.0-0.9. Algorithm: 0.9 if no visits either week, 0.85 if dropped to zero, 0.3-0.75 if declining, 0.2 if stable, 0.1 if improving.';

-- ============================================================================
-- EMAIL COMMAND CENTER
-- Business: Consolidate 7 accounts, AI triage, urgency scoring
-- Systems: IMAP (7 email accounts), WhatsApp (alerts)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS email;

CREATE TABLE IF NOT EXISTS email.accounts (
    account         VARCHAR PRIMARY KEY,
    business_line   VARCHAR NOT NULL,
    weight          DECIMAL(3,2),
    owner           VARCHAR DEFAULT 'Carlos de Varona'
);
COMMENT ON TABLE email.accounts IS 'Carlos manages 7 email accounts across business lines. This maps each account to its LOB for cross-business routing.';
COMMENT ON COLUMN email.accounts.account IS 'Email address (e.g., carlos@devarona.com). PK. Used to route emails to correct business_line.';
COMMENT ON COLUMN email.accounts.business_line IS 'Which LOB this account primarily serves: bakery, sportsbook, property, fitness, executive.';
COMMENT ON COLUMN email.accounts.weight IS 'Ingest volume weight (e.g., 0.35 for primary account). Used for load distribution.';

CREATE TABLE IF NOT EXISTS email.emails (
    email_id        VARCHAR PRIMARY KEY,
    account         VARCHAR NOT NULL REFERENCES email.accounts(account),
    sender          VARCHAR NOT NULL,
    subject         VARCHAR,
    body_preview    VARCHAR,
    date            TIMESTAMP NOT NULL,
    business_line   VARCHAR,
    urgency_score   INTEGER DEFAULT 0,
    action_required BOOLEAN DEFAULT FALSE,
    status          VARCHAR DEFAULT 'unresolved',
    message_id      VARCHAR UNIQUE,
    has_attachments BOOLEAN DEFAULT FALSE,
    attachment_names VARCHAR
);
COMMENT ON TABLE email.emails IS 'All emails across 7 accounts. Central intake for executive command center. Classified by business_line and urgency. CROSS-LOB BRIDGE: business_line links emails to bakery/sportsbook/property/fitness entities. NOTE: Vector embeddings stored on Neo4j (:Email) nodes, not in DuckDB. DuckDB is structured source of truth; Neo4j owns vectors + relationships.';
COMMENT ON COLUMN email.emails.account IS 'FK to email.accounts. Which email account received this message.';
COMMENT ON COLUMN email.emails.business_line IS 'Classified LOB: bakery, sportsbook, property, fitness, duel. CROSS-LOB KEY: enables linking emails to entities in other schemas.';
COMMENT ON COLUMN email.emails.urgency_score IS '1-10 score. HIGH (8-9): past due, emergency, legal, deadline. MEDIUM (6-7): invoice, payment, approval. LOW (3-4): marketing, newsletter.';
COMMENT ON COLUMN email.emails.action_required IS 'True if urgency_score >= 6. Surfaces on dashboard as actionable item.';
COMMENT ON COLUMN email.emails.status IS 'unresolved (default), in_progress, resolved, archived. Tracks email lifecycle.';
COMMENT ON COLUMN email.emails.message_id IS 'RFC 2822 Message-ID header. UNIQUE constraint for deduplication across IMAP syncs.';

CREATE TABLE IF NOT EXISTS email.attachments (
    attachment_id   VARCHAR PRIMARY KEY,
    email_id        VARCHAR NOT NULL REFERENCES email.emails(email_id),
    filename        VARCHAR NOT NULL,
    file_type       VARCHAR,
    size_bytes      INTEGER,
    extracted_path  VARCHAR
);
COMMENT ON TABLE email.attachments IS 'Email attachment metadata. ~30% of emails have attachments. Files stored locally at extracted_path.';
COMMENT ON COLUMN email.attachments.email_id IS 'FK to email.emails. Which email this attachment belongs to.';
COMMENT ON COLUMN email.attachments.file_type IS 'MIME type (application/pdf, image/jpeg, etc.). Used for auto-categorization.';

CREATE TABLE IF NOT EXISTS email.classified (
    email_id        VARCHAR PRIMARY KEY REFERENCES email.emails(email_id),
    account         VARCHAR,
    sender          VARCHAR,
    subject         VARCHAR,
    body_preview    VARCHAR,
    date            TIMESTAMP,
    business_line   VARCHAR,
    urgency_score   INTEGER,
    action_required BOOLEAN,
    status          VARCHAR
);
COMMENT ON TABLE email.classified IS 'Classified emails with computed urgency scores. Subset view of email.emails after triage engine runs. Top 10 action items feed the daily briefing.';

CREATE TABLE IF NOT EXISTS email.briefings (
    email_id        VARCHAR PRIMARY KEY REFERENCES email.emails(email_id),
    account         VARCHAR,
    sender          VARCHAR,
    subject         VARCHAR,
    body_preview    VARCHAR,
    date            TIMESTAMP,
    business_line   VARCHAR,
    urgency_score   INTEGER,
    action_required BOOLEAN,
    status          VARCHAR
);
COMMENT ON TABLE email.briefings IS 'Daily top-10 action-required emails ordered by urgency. This is what Carlos sees first each morning. Also exported as JSON for N8N/WhatsApp delivery.';
