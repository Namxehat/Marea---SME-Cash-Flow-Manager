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

BASE_DIR = Path(__file__).resolve().parent
DATA_CANDIDATES = [
    BASE_DIR / "convenience_store_2025_2026-v5.csv",
    BASE_DIR / "convenience_store_2025_2026-v4.csv",
    BASE_DIR / "convenience_store_2025_2026-v3.csv",
    BASE_DIR / "convenience_store_2025_2026-v2.csv",
    BASE_DIR / "convenience_store_2025_2026.csv",
]
DATA_PATH = next((p for p in DATA_CANDIDATES if p.exists()), DATA_CANDIDATES[-1])

OCEAN_THEME_CSS = """
<style>
    .stApp {
        background: linear-gradient(180deg, #f0f9ff 0%, #f8fafc 45%, #ffffff 100%);
        color: #0f172a;
    }
    [data-testid="stMetric"] {
        background-color: #ffffff;
        border: 1px solid #bae6fd;
        border-left: 4px solid #0284c7;
        border-radius: 10px;
        padding: 12px 16px;
        box-shadow: 0 1px 3px rgba(2, 132, 199, 0.06);
    }
    [data-testid="stMetricLabel"] {
        color: #0369a1;
        font-weight: 600;
    }
    [data-testid="stMetricValue"] {
        color: #0f172a;
        font-weight: 700;
    }
    .stButton > button[kind="primary"] {
        background: linear-gradient(90deg, #0284c7 0%, #0369a1 100%);
        color: #ffffff;
        border: none;
        border-radius: 8px;
        font-weight: 600;
    }
    .stButton > button[kind="primary"]:hover {
        background: linear-gradient(90deg, #0369a1 0%, #075985 100%);
        color: #ffffff;
    }
    div[data-testid="stExpander"] {
        background-color: #ffffff;
        border: 1px solid #e0f2fe;
        border-radius: 10px;
    }
</style>
"""


def _init_ledger_session_state() -> None:
    if "ledger_df" not in st.session_state:
        loaded = load_store_ledger(str(DATA_PATH))
        st.session_state["ledger_df"] = save_store_ledger(loaded)
    if "ledger_status_msg" not in st.session_state:
        st.session_state["ledger_status_msg"] = ""
    if "ledger_error_msg" not in st.session_state:
        st.session_state["ledger_error_msg"] = ""


def _build_line_chart(
    plot_df: pd.DataFrame,
    y_col: str,
    y_title: str,
    color_domain: list[str] | None = None,
    color_range: list[str] | None = None,
) -> alt.Chart:
    base = alt.Chart(plot_df).encode(
        x=alt.X("date:T", title="Date"),
        y=alt.Y(f"{y_col}:Q", title=y_title, scale=alt.Scale(zero=False)),
    )
    if "Series" in plot_df.columns:
        color_enc = (
            alt.Color(
                "Series:N",
                title="Series",
                scale=alt.Scale(domain=color_domain, range=color_range),
            )
            if color_domain and color_range
            else alt.Color("Series:N", title="Series")
        )
        line = base.mark_line(strokeWidth=2.5).encode(
            color=color_enc,
            tooltip=[
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip("Series:N", title="Series"),
                alt.Tooltip(f"{y_col}:Q", title=y_title, format=",.2f"),
            ],
        )
    else:
        line = base.mark_line(strokeWidth=2.5, color="#0284c7").encode(
            tooltip=[
                alt.Tooltip("date:T", title="Date"),
                alt.Tooltip(f"{y_col}:Q", title=y_title, format=",.2f"),
            ],
        )
    return line.properties(height=280).interactive()


def main() -> None:
    st.set_page_config(
        page_title="Rania's Convenience Store — Cashflow & Liquidity Copilot",
        page_icon="🌊",
        layout="wide",
    )
    st.markdown(OCEAN_THEME_CSS, unsafe_allow_html=True)
    _init_ledger_session_state()

    df: pd.DataFrame = st.session_state["ledger_df"]
    kpis = compute_financial_kpis(df)
    thresh_info = recommend_cashflow_threshold(df)

    st.title("🌊 Rania's Convenience Store — Cashflow & Liquidity Copilot")
    st.caption(
        f"📅 Reference Date: **{TODAY.strftime('%Y-%m-%d')}** | "
        f"👥 Staff: **{STORE_RULES['employees_count']}** | 🌴 Closed Sundays"
    )

    if st.session_state["ledger_error_msg"]:
        st.error(f"🚫 {st.session_state['ledger_error_msg']}")
    if st.session_state["ledger_status_msg"]:
        st.success(f"✅ {st.session_state['ledger_status_msg']}")

    st.subheader("🏦 1. Financial Position & Cash Overview")
    r1_1, r1_2, r1_3, r1_4 = st.columns(4)
    r1_1.metric("📈 Total Revenue", f"€{kpis['total_revenue']:,.2f}")
    r1_2.metric("📉 Operating Costs", f"€{kpis['operating_costs']:,.2f}")
    r1_3.metric("⚖️ Profit & Loss", f"€{kpis['profit_and_loss']:,.2f}")
    r1_4.metric("💵 Cash Balance", f"€{kpis['cash_balance']:,.2f}")

    r2_1, r2_2, r2_3, r2_4 = st.columns(4)
    r2_1.metric("🏦 Bank Balance", f"€{kpis['bank_balance']:,.2f}")
    r2_2.metric("🌊 Overdraft Used", f"€{kpis['overdraft_used']:,.2f}")
    r2_3.metric("🛟 Short-Term Borrowings", f"€{kpis['short_term_borrowings']:,.2f}")
    r2_4.metric("🧾 Total Debt & Overdraft", f"€{kpis['total_debt_and_overdraft']:,.2f}")

    with st.expander("➕ Add Transaction to Store Ledger", expanded=False):
        with st.form("add_ledger_tx_form", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns(4)
            tx_date = c1.date_input("📅 Date", value=TODAY.date())
            tx_type = c2.selectbox("📂 Transaction Type", options=["revenue", "expense", "inventory"])
            category = c3.text_input(
                "🏷️ Category",
                value="Sales" if tx_type == "revenue" else ("Inventory Payment" if tx_type == "inventory" else "Operating Expense"),
            )
            tx_status = c4.selectbox("📌 Status", options=["actual", "planned"])

            c5, c6, c7, c8 = st.columns(4)
            inv_type = c5.selectbox("📦 Inventory Type", options=["None"] + list(INVENTORY_CATALOG.keys()))
            payment_method = c6.selectbox("💳 Payment Method", options=["bank", "cash"])
            term_days = c7.number_input("⏱️ Payment Term (days)", min_value=0, max_value=180, value=STORE_RULES["default_dpo_days"], step=1)
            raw_amount = c8.number_input("💶 Amount (€)", min_value=0.0, value=0.0, step=10.0, format="%.2f")

            c9, c10, c11 = st.columns([2.5, 1, 1])
            description = c9.text_input("📝 Description", placeholder="e.g., Daily POS takings or supplier restock")
            quantity = c10.number_input("🔢 Quantity", min_value=0.0, value=0.0, step=1.0)
            unit_price = c11.number_input("🏷️ Unit Price (€)", min_value=0.0, value=0.0, step=0.5, format="%.2f")

            submitted = st.form_submit_button("💾 Save Transaction to Ledger", type="primary")
            if submitted:
                errors: list[str] = []
                if not description.strip():
                    errors.append("Please enter a transaction description.")
                if raw_amount <= 0.0:
                    errors.append("Amount must be greater than €0.00.")
                if tx_type == "inventory" and term_days > STORE_RULES["max_supplier_payment_days"]:
                    errors.append(f"Supplier payment term cannot exceed {STORE_RULES['max_supplier_payment_days']} days.")

                signed_amount = round(float(raw_amount), 2) if tx_type == "revenue" else -round(float(raw_amount), 2)
                if tx_status == "actual":
                    if category.strip().lower() in {"short-term borrowing", "loan"} and (kpis["short_term_borrowings"] + abs(signed_amount)) > STORE_RULES["max_short_term_borrowing"]:
                        errors.append(f"Short-term borrowing would exceed the €{STORE_RULES['max_short_term_borrowing']:,.0f} cap.")
                    if payment_method == "bank" and signed_amount < 0:
                        projected_bank = kpis["bank_balance"] + signed_amount
                        if projected_bank < -STORE_RULES["max_bank_overdraft"]:
                            errors.append(f"Bank outflow would exceed the €{STORE_RULES['max_bank_overdraft']:,.0f} overdraft limit.")

                if errors:
                    st.session_state["ledger_error_msg"] = " ".join(errors)
                    st.session_state["ledger_status_msg"] = ""
                    st.rerun()
                else:
                    next_num = len(df) + 1
                    new_row = {
                        "tx_id": f"TX-{next_num:04d}",
                        "date": pd.Timestamp(tx_date),
                        "description": description.strip(),
                        "category": category.strip() or "General",
                        "tx_type": tx_type,
                        "inventory_type": inv_type,
                        "amount": signed_amount,
                        "status": tx_status,
                        "payment_method": payment_method,
                        "quantity": float(quantity),
                        "unit_price": float(unit_price),
                        "payment_term_days": int(term_days),
                        "expected_delay_days": 0,
                        "entry_hash": "",
                    }
                    updated_df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
                    st.session_state["ledger_df"] = save_store_ledger(updated_df)
                    st.session_state["ledger_error_msg"] = ""
                    st.session_state["ledger_status_msg"] = f"Saved {new_row['tx_id']} ({description.strip()}, €{signed_amount:,.2f})."
                    st.rerun()

    st.divider()

    st.subheader("🚨 Cashflow Shortage Alert Threshold")
    t_col1, t_col2 = st.columns([2, 1])
    alert_threshold = t_col1.number_input(
        "🛡️ Cashflow Alert Threshold (€)",
        min_value=-10000.0,
        max_value=50000.0,
        value=float(thresh_info["recommended_threshold"]),
        step=100.0,
        format="%.2f",
    )
    t_col2.metric("💡 Recommended Threshold", f"€{thresh_info['recommended_threshold']:,.2f}")

    st.divider()

    tab_forecast, tab_ledger_audit = st.tabs(["📊 Forecast & Decisions", "Ledger & Audit"])

    with tab_forecast:
        apply_dpo_20 = bool(st.session_state.get("rec_dpo_20", False))
        apply_payroll_15th = bool(st.session_state.get("rec_payroll_15th", False))
        apply_loan_1000 = bool(st.session_state.get("rec_loan_1000", False))

        current_events: list[dict] = []
        for i in range(1, 6):
            ev_desc = str(st.session_state.get(f"ev_desc_{i}", "") or "").strip()
            ev_dmg = float(st.session_state.get(f"ev_dmg_{i}", 0.0) or 0.0)
            if ev_desc and ev_dmg > 0:
                current_events.append({
                    "description": ev_desc,
                    "affected_tx": st.session_state.get(f"ev_tx_{i}", "revenue"),
                    "affected_inventory": st.session_state.get(f"ev_inv_{i}", "All Inventories"),
                    "damage_pct": ev_dmg,
                    "start_date": st.session_state.get(f"ev_start_{i}", TODAY.date()),
                    "end_date": st.session_state.get(f"ev_end_{i}", (TODAY + timedelta(days=7)).date()),
                })

        has_changes = any([apply_dpo_20, apply_payroll_15th, apply_loan_1000]) or len(current_events) > 0

        if has_changes:
            st.subheader("🌊 2. Forecasted Cashflow Trajectory (Before vs. After Changes)")
        else:
            st.subheader("🌊 2. Forecasted Cashflow Trajectory")

        ctrl1, ctrl2 = st.columns([1, 2])
        horizon_days = ctrl1.selectbox("⏳ Forecast Window (Days)", options=[30, 60, 90], index=0)
        revenue_scenario = ctrl2.selectbox("🌤️ Revenue Scenario", options=list(REVENUE_SCENARIOS.keys()), index=1)
        st.caption(f"ℹ️ {REVENUE_SCENARIOS[revenue_scenario]['description']}")

        proj_df = build_owner_forecast(
            df=df,
            horizon_days=int(horizon_days),
            scenario=revenue_scenario,
            opening_cash=float(kpis["total_cash_and_bank"]),
            apply_dpo_20=apply_dpo_20,
            apply_payroll_15th=apply_payroll_15th,
            apply_loan_1000=apply_loan_1000,
            events=current_events,
        )

        alert_before = summarize_shortage_alerts(proj_df, threshold=float(alert_threshold), col="cum_cash_before")
        alert_after = summarize_shortage_alerts(proj_df, threshold=float(alert_threshold), col="cum_cash_after")

        alert_prefix = "**Before Changes Alert:**" if has_changes else "**Shortage Alert:**"
        ok_prefix = "**Before Changes:**" if has_changes else "**Liquidity Status:**"

        if alert_before["has_shortage"]:
            st.warning(
                f"⚠️ {alert_prefix} Cash falls below **€{alert_threshold:,.2f}** starting **{alert_before['first_alert_date']}** "
                f"(lowest projected balance: **€{alert_before['lowest_balance']:,.2f}** on **{alert_before['lowest_date']}**, "
                f"{alert_before['alert_days_count']} day(s) below threshold). "
                f"Causes: {' '.join(alert_before['causes'])}"
            )
        else:
            st.success(
                f"✅ {ok_prefix} Projected cash stays at or above **€{alert_threshold:,.2f}** over {horizon_days} days "
                f"(lowest balance: **€{alert_before['lowest_balance']:,.2f}** on **{alert_before['lowest_date']}**)."
            )

        if has_changes:
            after_status = (
                "no threshold breach"
                if not alert_after["has_shortage"]
                else f"first alert {alert_after['first_alert_date']}, {alert_after['alert_days_count']} day(s) below threshold"
            )
            st.info(
                f"🔄 **After Changes Comparison:** Lowest balance moves from **€{alert_before['lowest_balance']:,.2f}** "
                f"to **€{alert_after['lowest_balance']:,.2f}** ({after_status})."
            )

            cf_combined_df = proj_df.melt(
                id_vars=["date"],
                value_vars=["cum_cash_before", "cum_cash_after"],
                var_name="Series",
                value_name="Forecasted Cashflow (€)",
            )
            cf_combined_df["Series"] = cf_combined_df["Series"].map({
                "cum_cash_before": "Before Changes",
                "cum_cash_after": "After Changes",
            })
            st.altair_chart(
                _build_line_chart(
                    cf_combined_df,
                    y_col="Forecasted Cashflow (€)",
                    y_title="Cumulative Cashflow (€)",
                    color_domain=["Before Changes", "After Changes"],
                    color_range=["#64748b", "#0284c7"],
                ),
                use_container_width=True,
            )

            pr_combined_df = proj_df.melt(
                id_vars=["date"],
                value_vars=["cum_profit_before", "cum_profit_after"],
                var_name="Series",
                value_name="Cumulative Profit (€)",
            )
            pr_combined_df["Series"] = pr_combined_df["Series"].map({
                "cum_profit_before": "Before Changes",
                "cum_profit_after": "After Changes",
            })
            st.altair_chart(
                _build_line_chart(
                    pr_combined_df,
                    y_col="Cumulative Profit (€)",
                    y_title="Cumulative Profit (€)",
                    color_domain=["Before Changes", "After Changes"],
                    color_range=["#94a3b8", "#0ea5e9"],
                ),
                use_container_width=True,
            )
        else:
            st.altair_chart(
                _build_line_chart(proj_df, y_col="cum_cash_before", y_title="Cumulative Cashflow (€)"),
                use_container_width=True,
            )
            st.altair_chart(
                _build_line_chart(proj_df, y_col="cum_profit_before", y_title="Cumulative Profit (€)"),
                use_container_width=True,
            )

        st.divider()

        st.subheader("🧭 3. Liquidity & Working Capital Recommendations")
        st.caption("☑️ Toggle actions below to compare Before vs. After cash balance above.")

        with st.container(border=True):
            st.checkbox(
                "📦 **Action 1 — Supplier Payment Terms (DPO):** Extend supplier DPO to 20 days from 10/12/2026 to ease near-term cash outflows.",
                key="rec_dpo_20",
            )

        with st.container(border=True):
            st.checkbox(
                "💼 **Action 2 — Monthly Payroll Timing:** Align monthly payroll timing on the 15th (within policy rules, adjusted for French holidays).",
                key="rec_payroll_15th",
            )

        with st.container(border=True):
            st.checkbox(
                f"🛟 **Action 3 — Short-Term Liquidity Bridge:** Draw €{STORE_RULES['recommended_loan_amount']:,.0f} on 01/12/2026 and model {STORE_RULES['recommended_loan_term_days']}-day repayment + {STORE_RULES['recommended_loan_interest_pct']}% interest.",
                key="rec_loan_1000",
            )

        st.divider()

        st.subheader("⚡ 4. Non-Recurring Events Simulator (Up to 5 Events)")
        st.caption(f"📅 Start dates cannot be earlier than today (**{TODAY.strftime('%Y-%m-%d')}**).")

        active_events: list[dict] = []
        for i in range(1, 6):
            with st.expander(f"🌊 Non-Recurring Event #{i}", expanded=(i == 1)):
                c_desc, c_tx, c_inv, c_dmg, c_start, c_end = st.columns([2.2, 1.3, 1.5, 1.1, 1.3, 1.3])
                ev_desc = c_desc.text_input(
                    "📝 Event Description",
                    key=f"ev_desc_{i}",
                    placeholder="e.g., Local transport protest" if i == 1 else ("e.g., Banana supplier shortage" if i == 2 else ""),
                )
                ev_tx = c_tx.selectbox(
                    "📂 Affected Transaction",
                    options=["revenue", "inventories", "tax"],
                    key=f"ev_tx_{i}",
                )
                ev_inv = c_inv.selectbox(
                    "📦 Affected Inventory",
                    options=INVENTORY_OPTIONS_WITH_ALL,
                    key=f"ev_inv_{i}",
                )
                ev_dmg = c_dmg.number_input(
                    "📉 Damage / Impact (%)",
                    min_value=0.0,
                    max_value=100.0,
                    value=0.0,
                    step=5.0,
                    key=f"ev_dmg_{i}",
                )
                ev_start = c_start.date_input(
                    "📅 Start Date",
                    value=TODAY.date(),
                    min_value=TODAY.date(),
                    key=f"ev_start_{i}",
                )
                ev_end = c_end.date_input(
                    "🏁 End Date",
                    value=(TODAY + timedelta(days=7)).date(),
                    min_value=ev_start,
                    key=f"ev_end_{i}",
                )

                if ev_desc.strip() and ev_dmg > 0:
                    active_events.append({
                        "description": ev_desc.strip(),
                        "affected_tx": ev_tx,
                        "affected_inventory": ev_inv,
                        "damage_pct": ev_dmg,
                        "start_date": ev_start,
                        "end_date": ev_end,
                    })

        st.divider()

        st.subheader("📋 5. Non-Recurring Events Impact Summary")
        impact_summary = evaluate_non_recurring_events(active_events, df=df, scenario=revenue_scenario)
        s1, s2, s3 = st.columns(3)
        s1.metric("📉 Estimated Revenue Impact", f"€{impact_summary['total_revenue_delta']:,.2f}")
        s2.metric("📦 Estimated Inventory/Cost Delta", f"€{impact_summary['total_cost_delta']:,.2f}")
        s3.metric("🌊 Estimated Net Cashflow Impact", f"€{impact_summary['total_cashflow_delta']:,.2f}")

        if impact_summary["summaries"]:
            for line in impact_summary["summaries"]:
                st.write(f"🌊 {line}")
        else:
            st.info("ℹ️ No active non-recurring events entered yet. Add details in Section 4 above to see calculated impacts.")

    with tab_ledger_audit:
        st.subheader("📜 Recent Ledger Entries")
        st.dataframe(df.tail(15), use_container_width=True, hide_index=True)

        st.divider()

        st.subheader("🔐 Ledger Integrity & SHA-256 Hash Chain")
        audited_df, audit_summary = audit_ledger_integrity(df)
        a1, a2, a3 = st.columns(3)
        a1.metric("🛡️ Ledger Status", "Clean" if audit_summary["is_clean"] else "Issues Found")
        a2.metric("⚠️ Hash Mismatches", audit_summary["tampered_count"])
        a3.metric("👯 Duplicate Entries", audit_summary["duplicate_count"])
        st.dataframe(audited_df.tail(20), use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
