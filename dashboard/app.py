"""CAO Holdings — Operational Dashboard

Multi-LOB operational dashboard powered by BigQuery.
Deployed on GCP Cloud Run via Streamlit.
"""
import os
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from google.cloud import bigquery
from google.oauth2 import service_account
from datetime import datetime, timedelta

# === Config ===
PROJECT_ID = os.environ.get("GCP_PROJECT", "cao-bakery-1544556972380")
SA_FILE = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", None)

st.set_page_config(
    page_title="CAO Holdings — Operations",
    page_icon="🔴",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# === Styles — CAO brand: #dd3333 red / #a50c00 burgundy / Nunito font ===
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Nunito:wght@400;700;900&display=swap');
    html, body, [class*="st-"] { font-family: 'Nunito', sans-serif !important; }
    .main > div { padding-top: 1rem; }
    .metric-card {
        background: linear-gradient(135deg, #a50c00 0%, #dd3333 100%);
        border-radius: 12px; padding: 20px; color: white; text-align: center;
    }
    .metric-value { font-size: 2.2rem; font-weight: 900; margin: 4px 0; }
    .metric-label { font-size: 0.85rem; opacity: 0.8; }
    .metric-delta { font-size: 0.9rem; }
    .urgent { border-left: 4px solid #dd3333; padding-left: 12px; margin: 8px 0; }
    .warning { border-left: 4px solid #f59e0b; padding-left: 12px; margin: 8px 0; }
    .ok { border-left: 4px solid #22c55e; padding-left: 12px; margin: 8px 0; }
    div[data-testid="stMetric"] { background: #fff8f6; border-radius: 8px; padding: 12px; }
    .cao-logo { font-family: 'Nunito', sans-serif; font-weight: 900; font-size: 1.6rem;
                color: #dd3333; letter-spacing: 0.04em; line-height: 1; }
    .cao-sub  { font-size: 0.7rem; color: #a50c00; letter-spacing: 0.12em;
                text-transform: uppercase; font-weight: 700; }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_bq_client():
    """Get BigQuery client using service account or default credentials."""
    if SA_FILE and os.path.exists(SA_FILE):
        creds = service_account.Credentials.from_service_account_file(
            SA_FILE, scopes=["https://www.googleapis.com/auth/bigquery"]
        )
        return bigquery.Client(project=PROJECT_ID, credentials=creds)
    return bigquery.Client(project=PROJECT_ID)


@st.cache_data(ttl=300)
def run_query(query: str) -> pd.DataFrame:
    """Run a BigQuery query and return as DataFrame. Cached 5 min."""
    client = get_bq_client()
    return client.query(query).to_dataframe()


# === Navigation ===
PAGES = {
    "Command Center": "command_center",
    "Bakery": "bakery",
    "Email Intelligence": "email",
    "Sportsbook": "sportsbook",
    "Property": "property",
    "Fitness": "fitness",
}

# Sidebar
with st.sidebar:
    st.markdown('<div class="cao-logo">CAO</div><div class="cao-sub">Holdings</div>', unsafe_allow_html=True)
    st.divider()
    page = st.radio("", list(PAGES.keys()), label_visibility="collapsed")
    st.divider()
    st.caption(f"Last refresh: {datetime.now().strftime('%I:%M %p')}")
    if st.button("🔄 Refresh Data"):
        st.cache_data.clear()
        st.rerun()


# ============================================================
# PAGE: COMMAND CENTER
# ============================================================
def page_command_center():
    st.title("CAO Holdings — Command Center")
    st.caption(f"{datetime.now().strftime('%A, %B %d, %Y')}")

    # KPI row
    col1, col2, col3, col4 = st.columns(4)

    # Bakery KPI
    try:
        bakery_df = run_query(f"""
            SELECT COUNT(*) as email_count,
                   SUM(CASE WHEN has_attachments THEN 1 ELSE 0 END) as with_att
            FROM `{PROJECT_ID}.bakery.emails`
            WHERE account LIKE '%caobakerycafe%'
            AND date >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 24 HOUR)
        """)
        bakery_today = int(bakery_df.iloc[0]["email_count"]) if len(bakery_df) > 0 else 0
    except:
        bakery_today = 0

    with col1:
        st.metric("🍞 Bakery", f"{bakery_today} emails today", "Active")
    with col2:
        st.metric("🎰 Winin", "Pending", "Awaiting data")
    with col3:
        st.metric("🏠 RPM Miami", "Pending", "Awaiting data")
    with col4:
        st.metric("💪 Duo/Sweat", "Pending", "Awaiting data")

    st.divider()

    # Email overview
    col_left, col_right = st.columns([2, 1])

    with col_left:
        st.subheader("📧 Email Activity (Last 7 Days)")
        try:
            email_daily = run_query(f"""
                SELECT DATE(date) as day, account, COUNT(*) as cnt
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE date >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)
                GROUP BY day, account
                ORDER BY day
            """)
            if len(email_daily) > 0:
                fig = px.bar(email_daily, x="day", y="cnt", color="account",
                            title="Emails per Day by Account",
                            labels={"cnt": "Emails", "day": "Date"},
                            color_discrete_sequence=["#dd3333", "#a50c00"])
                fig.update_layout(height=350, margin=dict(t=40, b=20))
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("Email data loading...")
        except Exception as e:
            st.warning(f"Email data not available yet: {e}")

    with col_right:
        st.subheader("⚡ Action Items")
        try:
            urgent = run_query(f"""
                SELECT from_email, subject, date
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE labels LIKE '%IMPORTANT%'
                AND date >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 48 HOUR)
                ORDER BY date DESC
                LIMIT 10
            """)
            if len(urgent) > 0:
                for _, row in urgent.iterrows():
                    st.markdown(f"""<div class="urgent">
                        <strong>{row['subject'][:50]}</strong><br/>
                        <small>{row['from_email'][:30]}</small>
                    </div>""", unsafe_allow_html=True)
            else:
                st.success("No urgent items")
        except:
            st.info("Awaiting email classification")

    # Total stats
    st.divider()
    st.subheader("📊 Data Pipeline Status")
    try:
        stats = run_query(f"""
            SELECT
                account,
                COUNT(*) as total_emails,
                SUM(CASE WHEN has_attachments THEN 1 ELSE 0 END) as attachments,
                MIN(date) as earliest,
                MAX(date) as latest
            FROM `{PROJECT_ID}.bakery.emails`
            GROUP BY account
        """)
        if len(stats) > 0:
            st.dataframe(stats, use_container_width=True, hide_index=True)
        else:
            st.info("BigQuery ingest in progress...")
    except Exception as e:
        st.warning(f"Pipeline status unavailable: {e}")


# ============================================================
# PAGE: BAKERY
# ============================================================
def page_bakery():
    st.title("Bakery Operations")
    st.caption("CAO Bakery & Cafe — ~20 stores across South Florida")

    tab1, tab2, tab3 = st.tabs(["📊 Store Performance", "📦 Vendor Activity", "💰 Deposits"])

    with tab1:
        st.subheader("Store Email Volume (proxy for activity)")
        try:
            store_emails = run_query(f"""
                SELECT
                    CASE
                        WHEN LOWER(labels) LIKE '%doral%' THEN 'Doral'
                        WHEN LOWER(labels) LIKE '%south beach%' THEN 'South Beach'
                        WHEN LOWER(labels) LIKE '%hollywood%' THEN 'Hollywood'
                        WHEN LOWER(labels) LIKE '%coral way%' THEN 'Coral Way'
                        WHEN LOWER(labels) LIKE '%galloway%' THEN 'Galloway'
                        WHEN LOWER(labels) LIKE '%sunset%' THEN 'Sunset'
                        WHEN LOWER(labels) LIKE '%tampa%' THEN 'Tampa'
                        WHEN LOWER(labels) LIKE '%charlotte%' THEN 'Charlotte'
                        WHEN LOWER(labels) LIKE '%miramar%' THEN 'Miramar'
                        WHEN LOWER(labels) LIKE '%kendall%' THEN 'Kendall'
                        WHEN LOWER(labels) LIKE '%ocala%' THEN 'Ocala'
                        WHEN LOWER(labels) LIKE '%ftl%' THEN 'Fort Lauderdale'
                        WHEN LOWER(labels) LIKE '%islamorada%' THEN 'Islamorada'
                        ELSE 'Other'
                    END as store,
                    COUNT(*) as emails
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE account = 'yvette@caobakerycafe.com'
                GROUP BY store
                HAVING store != 'Other'
                ORDER BY emails DESC
            """)
            if len(store_emails) > 0:
                fig = px.bar(store_emails, x="store", y="emails",
                            color_discrete_sequence=["#dd3333"],
                            title="Email Volume by Store Location")
                fig.update_layout(height=400, margin=dict(t=40, b=20))
                st.plotly_chart(fig, use_container_width=True)
        except Exception as e:
            st.info(f"POS/R365 data pending intake form. Showing email proxy: {e}")

    with tab2:
        st.subheader("Vendor Email Activity")
        try:
            vendors = run_query(f"""
                SELECT from_email, COUNT(*) as emails,
                       MAX(date) as last_contact
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE LOWER(from_email) LIKE ANY ('%sysco%', '%pepsi%', '%doordash%',
                    '%grubhub%', '%uber%', '%toast%', '%amazon%')
                GROUP BY from_email
                ORDER BY emails DESC
                LIMIT 20
            """)
            if len(vendors) > 0:
                st.dataframe(vendors, use_container_width=True, hide_index=True)
        except:
            st.info("Vendor data loading...")

    with tab3:
        st.subheader("Deposit Tracking")
        st.info("💡 Deposit reconciliation activates once POS + bank data is connected via intake form.")


# ============================================================
# PAGE: EMAIL INTELLIGENCE
# ============================================================
def page_email():
    st.title("Email Intelligence")

    col1, col2, col3, col4 = st.columns(4)

    try:
        totals = run_query(f"""
            SELECT
                COUNT(*) as total,
                COUNT(DISTINCT from_email) as unique_senders,
                SUM(CASE WHEN has_attachments THEN 1 ELSE 0 END) as with_att,
                SUM(attachment_count) as total_att
            FROM `{PROJECT_ID}.bakery.emails`
        """)
        row = totals.iloc[0]
        col1.metric("Total Emails", f"{int(row['total']):,}")
        col2.metric("Unique Senders", f"{int(row['unique_senders']):,}")
        col3.metric("With Attachments", f"{int(row['with_att']):,}")
        col4.metric("Total Attachments", f"{int(row['total_att']):,}")
    except:
        col1.metric("Total Emails", "Loading...")

    st.divider()

    tab1, tab2, tab3 = st.tabs(["📈 Volume Trends", "👥 Top Senders", "🏷️ Labels"])

    with tab1:
        try:
            daily = run_query(f"""
                SELECT DATE(date) as day, COUNT(*) as emails
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE date IS NOT NULL
                GROUP BY day
                ORDER BY day DESC
                LIMIT 90
            """)
            if len(daily) > 0:
                fig = px.area(daily.sort_values("day"), x="day", y="emails",
                             title="Email Volume (Last 90 Days)",
                             color_discrete_sequence=["#dd3333"])
                fig.update_layout(height=400, margin=dict(t=40, b=20))
                st.plotly_chart(fig, use_container_width=True)
        except:
            st.info("Loading...")

    with tab2:
        try:
            senders = run_query(f"""
                SELECT from_email, from_name, COUNT(*) as emails,
                       MAX(date) as last_seen,
                       SUM(CASE WHEN has_attachments THEN 1 ELSE 0 END) as with_att
                FROM `{PROJECT_ID}.bakery.emails`
                GROUP BY from_email, from_name
                ORDER BY emails DESC
                LIMIT 50
            """)
            if len(senders) > 0:
                st.dataframe(senders, use_container_width=True, hide_index=True,
                            column_config={
                                "emails": st.column_config.NumberColumn("Emails", format="%d"),
                                "last_seen": st.column_config.DatetimeColumn("Last Seen", format="MMM DD, YYYY"),
                            })
        except:
            st.info("Loading...")

    with tab3:
        try:
            labels = run_query(f"""
                SELECT label, COUNT(*) as cnt
                FROM `{PROJECT_ID}.bakery.emails`,
                UNNEST(SPLIT(labels, ',')) as label
                WHERE label NOT IN ('INBOX', 'UNREAD', 'IMPORTANT', 'SENT',
                    'CATEGORY_UPDATES', 'CATEGORY_PROMOTIONS', 'CATEGORY_PERSONAL',
                    'CATEGORY_SOCIAL', 'CATEGORY_FORUMS', 'STARRED', 'YELLOW_STAR',
                    'DRAFT', 'SPAM', 'TRASH', 'CHAT', '')
                GROUP BY label
                ORDER BY cnt DESC
                LIMIT 40
            """)
            if len(labels) > 0:
                fig = px.treemap(labels, path=["label"], values="cnt",
                                title="Email Label Distribution",
                                color="cnt", color_continuous_scale=["#fff8f6", "#dd3333", "#a50c00"])
                fig.update_layout(height=500, margin=dict(t=40, b=20))
                st.plotly_chart(fig, use_container_width=True)
        except:
            st.info("Loading...")


# ============================================================
# PAGE: SPORTSBOOK
# ============================================================
def page_sportsbook():
    st.title("Winin Sportsbook — Puerto Rico")
    st.info("🔒 Sportsbook data pipeline activates once Winin platform credentials are provided via intake form.")

    col1, col2, col3 = st.columns(3)
    col1.metric("Deposits Today", "—")
    col2.metric("Auto-Credited", "—")
    col3.metric("Active Players", "—")

    st.subheader("Pipeline Status")
    st.markdown("""
    | Component | Status |
    |---|---|
    | ATH Movil email access | ⏳ Blocked — need Cdevarona@wininpr.com delegation |
    | Sportsbook platform API | ⏳ Blocked — need credentials from intake form |
    | Deposit automation flow | ✅ Built — `deposit_automation.json` ready |
    | Player validation flow | ✅ Built — `sportsbook/validation/deposits.py` ready |
    """)


# ============================================================
# PAGE: PROPERTY
# ============================================================
def page_property():
    st.title("RPM Miami — Rental Properties")
    st.info("🔒 Property data pipeline activates once Buildium credentials are provided via intake form.")

    col1, col2, col3 = st.columns(3)
    col1.metric("Total Units", "—")
    col2.metric("Occupied", "—")
    col3.metric("Delinquent", "—")

    st.subheader("Pipeline Status")
    st.markdown("""
    | Component | Status |
    |---|---|
    | Carlos@rpmmiami.com access | ⏳ Blocked — Microsoft 365 app password needed |
    | Buildium API | ⏳ Blocked — need credentials from intake form |
    | Rent monitoring flow | ✅ Built — `rent_monitoring.json` ready |
    | Payment alerting | ✅ Built — `property/alerting/rent_check.py` ready |
    """)


# ============================================================
# PAGE: FITNESS
# ============================================================
def page_fitness():
    st.title("Duo Recovery & Sweat 440")

    tab1, tab2 = st.tabs(["Duo Recovery", "Sweat 440"])

    with tab1:
        st.info("🔒 Fitness data pipeline activates once gym software credentials are provided.")

        try:
            duo_emails = run_query(f"""
                SELECT from_email, subject, date
                FROM `{PROJECT_ID}.bakery.emails`
                WHERE account = 'carlos@duorecovery.com'
                ORDER BY date DESC
                LIMIT 20
            """)
            if len(duo_emails) > 0:
                st.subheader(f"Recent Emails ({len(duo_emails)})")
                st.dataframe(duo_emails, use_container_width=True, hide_index=True)
            else:
                st.info("Duo Recovery emails loading...")
        except:
            st.info("Duo Recovery data pending...")

        st.subheader("Pipeline Status")
        st.markdown("""
        | Component | Status |
        |---|---|
        | Carlos@duorecovery.com | ✅ Connected — 87 emails pulled |
        | Mariana Tek API | ⏳ Blocked — need credentials |
        | Churn analysis flow | ✅ Built — `churn_monitoring.json` ready |
        """)

    with tab2:
        st.info("Sweat 440 — 3 manager email accounts pending setup.")


# ============================================================
# ROUTER
# ============================================================
page_func = PAGES[page]
if page_func == "command_center":
    page_command_center()
elif page_func == "bakery":
    page_bakery()
elif page_func == "email":
    page_email()
elif page_func == "sportsbook":
    page_sportsbook()
elif page_func == "property":
    page_property()
elif page_func == "fitness":
    page_fitness()

# Footer
st.divider()
st.caption("CAO Holdings — Operations Platform · Real-Time Data Solutions LLC · Powered by DuckDB + Neo4j + Ollama")
