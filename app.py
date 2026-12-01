from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import altair as alt
import pandas as pd
import streamlit as st

from finance_engine import (
    INVENTORY_CATALOG,
    INVENTORY_OPTIONS_WITH_ALL,
    REVENUE_SCENARIOS,
    STORE_RULES,
    TODAY,
    audit_ledger_integrity,
    build_owner_forecast,
    compute_financial_kpis,
    evaluate_non_recurring_events,
    load_store_ledger,
    recommend_cashflow_threshold,
    save_store_ledger,
    summarize_shortage_alerts,
)

st.set_page_config(
    page_title="Maréa — Ocean Cash Flow & Ledger",
    page_icon="🌊",
    layout="wide",
)

# --- OCEAN THEME STYLING ---
st.markdown(
    """
    <style>
        .stApp {
            background: linear-gradient(180deg, #EBF8FF 0%, #F7FCFF 42%, #FFFFFF 100%);
            color: #0B2545;
        }
        [data-testid="stHeader"] {
            background: rgba(11, 37, 69, 0.03);
            backdrop-filter: blur(6px);
        }
        h1, h2, h3 {
            color: #0A3A5C !important;
            letter-spacing: -0.01em;
        }
        [data-testid="stMetric"] {
            background: linear-gradient(135deg, #FFFFFF 0%, #E0F4FC 100%);
            border: 1px solid #B8E2F4;
            border-left: 5px solid #0284C7;
            border-radius: 12px;
            padding: 14px 18px;
            box-shadow: 0 4px 14px rgba(2, 132, 199, 0.08);
        }
        [data-testid="stMetricLabel"] {
            color: #0F4C75 !important;
            font-weight: 600;
        }
        [data-testid="stMetricValue"] {
            color: #072A48 !important;
            font-weight: 700;
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: rgba(255, 255, 255, 0.92);
            border: 1px solid #BAE6FD !important;
            border-radius: 12px !important;
            box-shadow: 0 3px 10px rgba(14, 116, 144, 0.06);
        }
        .stButton > button, .stFormSubmitButton > button, [data-testid="stDownloadButton"] > button {
            background: linear-gradient(90deg, #0369A1 0%, #0D9488 100%);
            color: #FFFFFF !important;
            border: none;
            border-radius: 8px;
            font-weight: 600;
            box-shadow: 0 3px 8px rgba(3, 105, 161, 0.22);
        }
        .stButton > button:hover, .stFormSubmitButton > button:hover, [data-testid="stDownloadButton"] > button:hover {
            background: linear-gradient(90deg, #075985 0%, #0F766E 100%);
            color: #FFFFFF !important;
        }
        hr {
            border-color: #BAE6FD !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

BASE_DIR = Path(__file__).parent
CANDIDATE_CSVS = [
    BASE_DIR / "convenience_store_2025_2026.csv",
    BASE_DIR / "convenience_store_2025_2026-v5.csv",
    BASE_DIR / "convenience_store_2025_2026-v4.csv",
    BASE_DIR / "convenience_store_2025_2026-v3.csv",
    BASE_DIR / "convenience_store_2025_2026-v2.csv",
    BASE_DIR / "convenience_store_2025_2026 (1).csv",
]
CSV_PATH = next((p for p in CANDIDATE_CSVS if p.exists()), CANDIDATE_CSVS[0])

USERS = {
    "Nam": {"role": "employee", "label": "🐚 Nam — Store Employee"},
    "Noelle": {"role": "accountant", "label": "🧭 Noelle — Accountant"},
    "Rania": {"role": "owner", "label": "⚓ Rania — Store Owner"},
}
DEMO_PIN = "123456"

ACCOUNTANT_CATEGORIES_BY_TYPE = {
    "revenue": ["Daily Sales", "Other Revenue"],
    "inventory": ["Inventory Receipt", "Inventory Payment"],
    "expense": ["Payroll", "Rent", "Tax", "Other Store Expense"],
    "financing": ["Bank Overdraft", "Short-Term Borrowing"],
}

ACCOUNTANT_INVENTORY_BY_TYPE = {
    "revenue": INVENTORY_OPTIONS_WITH_ALL,
    "inventory": list(INVENTORY_CATALOG.keys()) + ["All Inventories"],
    "expense": ["None"],
    "financing": ["None"],
}

if "ledger_df" not in st.session_state:
    if CSV_PATH.exists():
        st.session_state.ledger_df = load_store_ledger(str(CSV_PATH))
    else:
        st.error(
            f"🌊 Dataset not found at `{CSV_PATH}`. Please place `convenience_store_2025_2026.csv` "
            "in the repository root folder."
        )
        st.stop()

if "auth_user" not in st.session_state:
    st.session_state.auth_user = None


def next_tx_id(df: pd.DataFrame) -> str:
    nums = []
    if not df.empty and "tx_id" in df.columns:
        for val in df["tx_id"].astype(str):
            if val.startswith("TX-") and val[3:].isdigit():
                nums.append(int(val[3:]))
    nxt = (max(nums) + 1) if nums else 1
    return f"TX-{nxt:04d}"


def _parse_uploaded_ledger(uploaded_file) -> pd.DataFrame:
    name = uploaded_file.name.lower()
    if name.endswith(".xlsx") or name.endswith(".xls"):
        raw = pd.read_excel(uploaded_file)
    else:
        raw = pd.read_csv(uploaded_file)

    normalized = pd.DataFrame()
    col_map = {c.strip().lower(): c for c in raw.columns}

    def _pick(candidates: list[str], default=None):
        for cand in candidates:
            if cand in col_map:
                return raw[col_map[cand]]
        return default

    date_s = _pick(["date", "tx_date", "due_date"])
    amt_s = _pick(["amount", "value", "cashflow"])
    type_s = _pick(["tx_type", "type", "flow_type"])
    status_s = _pick(["status", "state"])
    desc_s = _pick(["description", "desc", "label", "notes"])
    cat_s = _pick(["category", "cat"])

    n_rows = len(raw)
    normalized["tx_id"] = [f"IMP-{i+1:04d}" for i in range(n_rows)]
    normalized["date"] = pd.to_datetime(date_s, errors="coerce") if date_s is not None else pd.Timestamp(TODAY)
    normalized["date"] = normalized["date"].fillna(pd.Timestamp(TODAY))
    normalized["description"] = desc_s.astype(str) if desc_s is not None else "Imported Entry"
    normalized["category"] = cat_s.astype(str) if cat_s is not None else "Imported Flow"

    raw_amt = pd.to_numeric(amt_s, errors="coerce").fillna(0.0) if amt_s is not None else pd.Series([0.0] * n_rows)
    if type_s is not None:
        normalized["tx_type"] = type_s.astype(str).str.strip().str.lower()
    else:
        normalized["tx_type"] = ["revenue" if v >= 0 else "expense" for v in raw_amt]

    normalized["inventory_type"] = "None"
    normalized["amount"] = raw_amt
    normalized["status"] = status_s.astype(str).str.strip().str.lower() if status_s is not None else "planned"
    normalized["payment_method"] = "bank"
    normalized["quantity"] = 0.0
    normalized["unit_price"] = 0.0
    normalized["payment_term_days"] = 0
    normalized["expected_delay_days"] = 0
    normalized["entry_hash"] = ""
    return normalized


# --- LOGIN GATE ---
if st.session_state.auth_user is None:
    st.title("🌊 Maréa — Convenience Store Cash Flow Manager")
    st.caption("⚓ Sign in with your username and 6-digit PIN (demo PIN for all accounts: `123456`).")

    with st.container(border=True):
        with st.form("login_form"):
            username = st.selectbox("👤 Username", options=list(USERS.keys()))
            pin = st.text_input("🔑 6-Digit Password", type="password", max_chars=6, placeholder="123456")
            submitted = st.form_submit_button("🚢 Sign In")

            if submitted:
                if not pin.isdigit() or len(pin) != 6:
                    st.error("⚠️ Password must be a 6-digit number.")
                elif pin != DEMO_PIN:
                    st.error("❌ Invalid 6-digit password. For demonstration, use `123456`.")
                else:
                    st.session_state.auth_user = username
                    st.rerun()
    st.stop()


current_user = st.session_state.auth_user
user_meta = USERS[current_user]
role = user_meta["role"]

col_title, col_logout = st.columns([5, 1])
with col_title:
    st.title("🌊 Maréa — SME Cash Flow & Ledger")
    st.caption(
        f"⚓ Signed in as **{user_meta['label']}** | 📅 Reference Date: **{TODAY.strftime('%Y-%m-%d')}** | "
        f"👥 Staff: **{STORE_RULES['employees_count']}** | 🌴 Closed Sundays"
    )
with col_logout:
    st.write("")
    if st.button("🚪 Sign Out"):
        st.session_state.auth_user = None
        st.rerun()

df = st.session_state.ledger_df


# ==============================================================================
# ROLE 1: NAM (EMPLOYEE)
# ==============================================================================
if role == "employee":
    st.subheader("🐚 Employee Transaction Entry (Sales & Inventory Receipts)")
    st.info("🌊 Record **revenue** (sales) or **inventory** receipts. Entries are validated and saved to the ledger.")

    tx_type = st.selectbox("📦 Type of Transaction", options=["revenue", "inventory"])

    st.markdown("#### 🧾 Transaction Line Item")
    c_inv, c_qty, c_auto = st.columns(3)
    inv_choice = c_inv.selectbox("🛒 Type of Inventory", options=list(INVENTORY_CATALOG.keys()))
    default_price = INVENTORY_CATALOG[inv_choice]
    qty_val = c_qty.number_input("🔢 Number of Inventory (Units)", min_value=0.0, value=10.0, step=1.0)

    if tx_type == "revenue":
        c_auto.number_input(
            "💶 Auto-Calculated Total Amount (€)",
            min_value=0.0,
            value=round(qty_val * default_price, 2),
            step=1.0,
            disabled=True,
        )
        computed_total = round(qty_val * default_price, 2)
    else:
        c_auto.text_input(
            "💶 Auto-Calculated Total Amount (€)",
            value="Not applicable for inventory receipt",
            disabled=True,
        )
        computed_total = round(qty_val * default_price * 0.65, 2)

    with st.container(border=True):
        with st.form("employee_tx_form", clear_on_submit=True):
            tx_date = st.date_input("📅 Transaction Date", value=TODAY.date())
            desc = st.text_input(
                "📝 Description",
                value=f"{'Client Sale' if tx_type == 'revenue' else 'Inventory Receipt'} — {inv_choice}",
            )
            pay_method = st.selectbox("💳 Payment Method", options=["cash", "bank"])
            save_btn = st.form_submit_button("💾 Save Transaction to CSV")

            if save_btn:
                errors = []
                if qty_val <= 0:
                    errors.append("Number of inventory must be greater than 0.")
                if not desc.strip():
                    errors.append("Description cannot be empty.")
                if tx_type == "revenue" and computed_total <= 0:
                    errors.append("Calculated revenue amount must be positive.")

                if errors:
                    for err in errors:
                        st.error(f"⚠️ {err}")
                else:
                    signed_amt = computed_total if tx_type == "revenue" else -computed_total
                    new_row = pd.DataFrame([{
                        "tx_id": next_tx_id(df),
                        "date": pd.to_datetime(tx_date).normalize(),
                        "description": desc.strip(),
                        "category": "Daily Sales" if tx_type == "revenue" else "Inventory Receipt",
                        "tx_type": tx_type,
                        "inventory_type": inv_choice,
                        "quantity": float(qty_val),
                        "unit_price": float(default_price),
                        "amount": float(signed_amt),
                        "payment_method": pay_method,
                        "status": "actual",
                        "payment_term_days": 0 if tx_type == "revenue" else STORE_RULES["default_dpo_days"],
                        "expected_delay_days": 0,
                        "entry_hash": "",
                    }])
                    updated = pd.concat([df, new_row], ignore_index=True)
                    st.session_state.ledger_df = save_store_ledger(updated, str(CSV_PATH) if CSV_PATH.exists() else None)
                    st.success(f"✅ Saved {tx_type} entry (€{abs(signed_amt):,.2f}).")
                    st.rerun()


# ==============================================================================
# ROLE 2: NOELLE (ACCOUNTANT)
# ==============================================================================
elif role == "accountant":
    st.subheader("🧭 Accountant Ledger Entry, Import & Policy Controls")
    st.caption(
        f"🏦 Payment Channel: **bank** | ⏳ Max supplier payment term = **{STORE_RULES['max_supplier_payment_days']} days** "
        f"(default {STORE_RULES['default_dpo_days']} days) | 💼 Payroll normally on the **{STORE_RULES['normal_payroll_day']}th** "
        f"(latest **{STORE_RULES['latest_payroll_day']}th**, adjusted for French holidays) | "
        f"🌊 Max overdraft = **€{STORE_RULES['max_bank_overdraft']:,.0f}** | 🛟 Max short-term borrowing = **€{STORE_RULES['max_short_term_borrowing']:,.0f}**."
    )

    c1, c2, c3 = st.columns(3)
    tx_type = c1.selectbox(
        "📂 Transaction Type",
        options=list(ACCOUNTANT_CATEGORIES_BY_TYPE.keys()),
        key="acc_tx_type",
    )
    category = c2.selectbox(
        "🏷️ Category",
        options=ACCOUNTANT_CATEGORIES_BY_TYPE[tx_type],
        key=f"acc_category_{tx_type}",
    )
    inv_type = c3.selectbox(
        "📦 Inventory / Scope",
        options=ACCOUNTANT_INVENTORY_BY_TYPE[tx_type],
        key=f"acc_inv_{tx_type}",
    )

    pay_method = "bank"

    with st.container(border=True):
        with st.form("accountant_tx_form", clear_on_submit=True):
            c5, c6, c7, c8 = st.columns(4)
            tx_date = c5.date_input("📅 Date", value=TODAY.date())
            raw_amount = c6.number_input("💶 Amount (€, positive magnitude)", min_value=0.01, value=500.0, step=50.0)
            term_days = c7.number_input("⏱️ Payment Term (days)", min_value=0, max_value=180, value=STORE_RULES["default_dpo_days"], step=1)
            status_val = c8.selectbox("📌 Status", options=["actual", "planned"])

            desc = st.text_input("📝 Accounting Description / Reference", placeholder="e.g., November Supplier Settlement or Tax Filing")
            submitted = st.form_submit_button("💾 Record & Save Ledger")

            if submitted:
                errors = []
                if not desc.strip():
                    errors.append("Please enter an accounting description.")
                if tx_type == "inventory" and term_days > STORE_RULES["max_supplier_payment_days"]:
                    errors.append(f"Supplier payment term cannot exceed {STORE_RULES['max_supplier_payment_days']} days.")

                kpis = compute_financial_kpis(df)
                is_inflow = tx_type == "revenue" or category == "Short-Term Borrowing"
                signed_amt = float(raw_amount) if is_inflow else -float(raw_amount)

                if category == "Short-Term Borrowing" and (kpis["short_term_borrowings"] + raw_amount) > STORE_RULES["max_short_term_borrowing"]:
                    errors.append(f"Short-term borrowing would exceed the €{STORE_RULES['max_short_term_borrowing']:,.0f} cap.")
                if signed_amt < 0:
                    projected_bank = kpis["bank_balance"] + signed_amt
                    if projected_bank < -STORE_RULES["max_bank_overdraft"]:
                        errors.append(f"Bank outflow would exceed the €{STORE_RULES['max_bank_overdraft']:,.0f} overdraft limit.")

                if errors:
                    for err in errors:
                        st.error(f"⚠️ {err}")
                else:
                    final_date = pd.to_datetime(tx_date).normalize()
                    new_row = pd.DataFrame([{
                        "tx_id": next_tx_id(df),
                        "date": final_date,
                        "description": desc.strip(),
                        "category": category,
                        "tx_type": tx_type,
                        "inventory_type": inv_type,
                        "quantity": 0.0,
                        "unit_price": 0.0,
                        "amount": signed_amt,
                        "payment_method": pay_method,
                        "status": status_val,
                        "payment_term_days": int(term_days),
                        "expected_delay_days": 0,
                        "entry_hash": "",
                    }])
                    updated = pd.concat([df, new_row], ignore_index=True)
                    st.session_state.ledger_df = save_store_ledger(updated, str(CSV_PATH) if CSV_PATH.exists() else None)
                    st.success("✅ Recorded entry and recomputed SHA-256 hash chain.")
                    st.rerun()

    st.markdown("#### 📥 Import CSV or Excel Transactions")
    uploaded_file = st.file_uploader("Upload CSV or Excel (.xlsx/.xls) file", type=["csv", "xlsx", "xls"])
    if uploaded_file
