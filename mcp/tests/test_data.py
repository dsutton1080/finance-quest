from datetime import date
from pathlib import Path

from finance_mcp import data

CFG = data.Config(db_path=Path("x"), ledger_path=Path("x"),
                  income_name_patterns=["acme payroll"], internal_transfer_patterns=["autosave"])


def t(tid, d, amt, primary, detailed="", kind="depository", name="x", acct=None):
    return {"transaction_id": tid, "account_id": acct or kind, "date": d, "amount": amt, "name": name, "merchant_name": None,
            "merchant": name, "pfc_primary": primary, "pfc_detailed": detailed,
            "category": primary, "acct_kind": kind}


def flows(txns):
    data.classify(txns, CFG)
    return {x["transaction_id"]: x["flow"] for x in txns}


def test_flow_reasons_and_unchanged_buckets():
    rows = [t("out", "2026-05-01", 500, "LOAN_PAYMENTS", data.CARD_PAYMENT),
            t("in", "2026-05-01", -500, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
            t("pattern", "2026-05-01", 1, "OTHER", name="autosave"),
            t("refund", "2026-05-01", -2, "GENERAL_MERCHANDISE", kind="credit", name="refund"),
            t("incoming", "2026-05-01", -3, "LOAN_PAYMENTS", kind="credit", name="payment"),
            t("unlinked", "2026-05-01", 4, "LOAN_PAYMENTS", data.CARD_PAYMENT),
            t("invest", "2026-05-01", 5, "TRANSFER_OUT", data.INVESTMENT_OUT),
            t("income", "2026-05-01", -6, "INCOME"),
            t("transfer", "2026-05-01", 7, "TRANSFER_OUT"),
            t("spend", "2026-05-01", 8, "FOOD_AND_DRINK")]
    data.classify(rows, CFG)
    assert [r["flow"] for r in rows] == ["internal", "internal", "internal", "spending", "internal", "card_payment_unlinked", "investment", "income", "external_transfer_out", "spending"]
    assert [r["flow_reason"]["code"] for r in rows] == ["matched_transfer", "matched_transfer", "internal_pattern", "card_refund", "incoming_card_payment", "card_payment_unlinked", "investment", "income", "plaid_transfer_category", "default_spending"]
    assert rows[0]["flow_reason"]["detail"][0]["transaction_id"] == "in"


def test_linked_card_payment_is_internal_unlinked_is_spending():
    f = flows([
        t("out", "2026-05-01", 500, "LOAN_PAYMENTS", data.CARD_PAYMENT),
        t("in", "2026-05-03", -500, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
        t("apple", "2026-05-02", 300, "LOAN_PAYMENTS", data.CARD_PAYMENT),
    ])
    assert f == {"out": "internal", "in": "internal", "apple": "card_payment_unlinked"}


def test_card_payment_match_requires_amount_and_window():
    f = flows([
        t("out", "2026-05-01", 500, "LOAN_PAYMENTS", data.CARD_PAYMENT),
        t("in", "2026-05-20", -500, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
    ])
    assert f["out"] == "card_payment_unlinked"


def test_income_patterns_transfers_and_refunds():
    f = flows([
        t("pay", "2026-05-01", -2000, "TRANSFER_IN", "TRANSFER_IN_DEPOSIT", name="ACME PAYROLL DEP"),
        t("dep", "2026-05-01", -50, "TRANSFER_IN", "TRANSFER_IN_DEPOSIT"),
        t("sav", "2026-05-01", 100, "TRANSFER_OUT", "TRANSFER_OUT_SAVINGS"),
        t("sav_in", "2026-05-01", -100, "TRANSFER_IN", "TRANSFER_IN_ACCOUNT_TRANSFER", acct="savings"),
        t("zel", "2026-05-01", 80, "TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS"),
        t("auto", "2026-05-01", 25, "GENERAL_SERVICES", name="AutoSave app"),
        t("refund", "2026-05-01", -30, "GENERAL_MERCHANDISE"),
        t("int", "2026-05-01", -1, "INCOME", "INCOME_INTEREST_EARNED"),
    ])
    assert f == {"pay": "income", "dep": "other_inflow", "sav": "internal", "sav_in": "internal",
                 "zel": "external_transfer_out",
                 "auto": "internal", "refund": "spending", "int": "income"}


def test_month_summaries_marks_partial_months_and_nets():
    txns = [
        t("a", "2026-04-20", -3000, "INCOME"), t("b", "2026-05-02", -3000, "INCOME"),
        t("c", "2026-05-05", 1000, "FOOD_AND_DRINK"), t("d", "2026-05-06", -100, "FOOD_AND_DRINK"),
        t("e", "2026-05-07", 200, "TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS"),
    ]
    data.classify(txns, CFG)
    months = data.month_summaries(txns, date(2026, 4, 15), date(2026, 6, 3))
    apr, may = months
    assert not apr["complete"] and may["complete"]
    assert may["spending"] == 900 and may["net"] == 3000 - 900 - 200
    avgs = data.averages(months)
    assert avgs["complete_months_used"] == 1 and avgs["avg_monthly_net"] == 1900


def test_affordability_flags():
    bal = {"checking_available": 1000.0, "savings_total": 5000.0,
           "credit_card_balance": 2000.0, "credit_card_limit": 5000.0}
    avgs = {"avg_monthly_spending": 2000.0, "avg_monthly_net": -50.0}
    r = data.affordability(price=1500, pay_with="checking", balances=bal, avgs=avgs,
                           recurring_monthly_cost=0, protected_savings=0, card_paid_in_full=True)
    assert r["facts"]["checking_available_after"] == -500
    assert r["facts"]["emergency_fund_months_after"] == 2.2
    assert r["facts"]["months_of_net_to_save_for_it"] is None
    assert any("exceeds available checking" in f for f in r["flags"])
    assert any("under 3 months" in f for f in r["flags"])
    r = data.affordability(price=1500, pay_with="credit_card", balances=bal, avgs=avgs,
                           recurring_monthly_cost=0, protected_savings=0, card_paid_in_full=False)
    assert r["facts"]["credit_utilization_pct_after"] == 70.0
    assert any("interest" in f for f in r["flags"])


def test_authorizer_blocks_access_token(tmp_path):
    import sqlite3
    db = tmp_path / "f.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE items (item_id TEXT, access_token TEXT, institution_name TEXT)")
    c.execute("INSERT INTO items VALUES ('i', 'secret', 'Bank')"); c.commit(); c.close()
    conn = data.connect(db)
    assert conn.execute("SELECT institution_name FROM items").fetchone()[0] == "Bank"
    try:
        conn.execute("SELECT access_token FROM items").fetchall()
        assert False, "access_token readable"
    except sqlite3.DatabaseError:
        pass
    try:
        conn.execute("DELETE FROM items")
        assert False, "write allowed"
    except sqlite3.OperationalError:
        pass


def test_card_payment_received_mislabeled_as_income_matches():
    f = flows([
        t("out", "2026-08-01", 4000, "LOAN_PAYMENTS", data.CARD_PAYMENT),
        t("in", "2026-08-03", -4000, "INCOME", "INCOME_SALARY", kind="credit"),
        t("stray", "2026-08-05", -50, "INCOME", "INCOME_SALARY", kind="credit"),
    ])
    assert f == {"out": "internal", "in": "internal", "stray": "internal"}


def test_transfer_between_linked_banks_and_investment():
    f = flows([
        t("card_out", "2026-08-01", 1000, "TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER", acct="hysav"),
        t("cu_in", "2026-08-02", -1000, "TRANSFER_IN", "TRANSFER_IN_DEPOSIT", acct="acmecu"),
        t("fid", "2026-08-02", 2500, "TRANSFER_OUT", data.INVESTMENT_OUT, acct="acmecu"),
    ])
    assert f == {"card_out": "internal", "cu_in": "internal", "fid": "investment"}


def test_same_account_opposite_amounts_do_not_match():
    f = flows([
        t("o", "2026-08-01", 100, "TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", acct="a"),
        t("i", "2026-08-02", -100, "TRANSFER_IN", "TRANSFER_IN_DEPOSIT", acct="a"),
    ])
    assert f == {"o": "external_transfer_out", "i": "other_inflow"}


def test_split_card_payment_both_directions():
    f = flows([
        t("debit", "2026-08-01", 500, "LOAN_PAYMENTS", data.CARD_PAYMENT),
        t("c1", "2026-08-02", -300, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
        t("c2", "2026-08-03", -200, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
        t("d1", "2026-09-01", 100, "LOAN_PAYMENTS", data.CARD_PAYMENT, acct="chk1"),
        t("d2", "2026-09-01", 150, "LOAN_PAYMENTS", data.CARD_PAYMENT, acct="chk2"),
        t("credit", "2026-09-02", -250, "LOAN_PAYMENTS", data.CARD_PAYMENT, kind="credit"),
    ])
    assert set(f.values()) == {"internal"}


def test_affordability_carried_card_balance_keeps_cash():
    bal = {"checking_available": 1000.0, "savings_total": 5000.0,
           "credit_card_balance": 0.0, "credit_card_limit": 5000.0}
    avgs = {"avg_monthly_spending": 2000.0, "avg_monthly_net": 100.0}
    r = data.affordability(price=600, pay_with="credit_card", balances=bal, avgs=avgs,
                           recurring_monthly_cost=0, protected_savings=0, card_paid_in_full=False)
    assert r["facts"]["checking_plus_unprotected_savings_after"] == 6000
    assert r["facts"]["amount_carried_on_card"] == 600


def test_freshness_uses_oldest_item_sync():
    import sqlite3
    from datetime import datetime, timezone
    c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE accounts (balance_updated_at TEXT, hidden INT, is_business INT, item_id TEXT);
        CREATE TABLE items (item_id TEXT, institution_name TEXT, status TEXT);
        CREATE TABLE sync_state (item_id TEXT, last_sync_at TEXT, last_sync_status TEXT);
        INSERT INTO accounts VALUES ('2026-10-11T00:00:00+00:00', 0, 0, 'a'), ('2026-10-11T00:00:00+00:00', 0, 0, 'b');
        INSERT INTO items VALUES ('a', 'Acme CU', 'ok'), ('b', 'Acme Card', 'ok');
        INSERT INTO sync_state VALUES ('a', '2026-10-11T00:00:00+00:00', 'ok'), ('b', '2026-09-01T00:00:00+00:00', 'ok');
    """)
    f = data.freshness(c, datetime(2026, 10, 11, 12, tzinfo=timezone.utc))
    assert f["transactions_synced_through"] == "2026-09-01"
    assert any("Acme Card" in w for w in f["warnings"])


def test_ledger_tz_label():
    d = data._ledger_dt({"occurred_at": "2026-05-15T01:23:00", "tz_label": "EDT"})
    assert d.utcoffset().total_seconds() == -4 * 3600


def test_peer_payment_never_pairs_and_closest_date_wins():
    f = flows([
        t("zelle", "2026-06-11", 100, "TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS",
          name="ZELLE DB SOMEONE", acct="chk"),
        t("s_out", "2026-06-12", 100, "TRANSFER_OUT", "TRANSFER_OUT_SAVINGS", acct="sav1"),
        t("s_in", "2026-06-12", -100, "TRANSFER_IN", "TRANSFER_IN_ACCOUNT_TRANSFER", acct="sav2"),
        t("far_out", "2026-06-06", 100, "TRANSFER_OUT", "TRANSFER_OUT_SAVINGS", acct="sav3"),
    ])
    assert f["zelle"] == "external_transfer_out"
    assert f["s_out"] == f["s_in"] == "internal"
    assert f["far_out"] == "external_transfer_out"


def test_unmatched_account_transfer_is_not_internal():
    f = flows([t("apple_cash", "2026-08-10", 61.20, "TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER",
                 name="POS Debit APPLE CASH SENT")])
    assert f["apple_cash"] == "external_transfer_out"


def test_labels_and_notes(tmp_path):
    (tmp_path / "notes.md").write_text("- Kindfund is giving.\n")
    (tmp_path / "c.json").write_text('{"db_path": "x", "ledger_path": "y", "notes_path": "notes.md",'
                                     ' "category_labels": {"GOVERNMENT_AND_NON_PROFIT": "Giving & Donations"}}')
    cfg = data.Config.load(tmp_path / "c.json")
    assert cfg.label("GOVERNMENT_AND_NON_PROFIT") == "Giving & Donations"
    assert cfg.label("FOOD_AND_DRINK") == "Food & Drink"
    assert cfg.label("OTHER") == "Other"
    assert "Kindfund" in cfg.notes()


def _stream(source, acct, merchant, amt, freq="MONTHLY", due="2026-10-20"):
    return {"source": source, "account_id": acct, "merchant_name": merchant, "frequency": freq,
            "last_amount": amt, "average_amount": amt, "next_due_date": due, "last_date": "2026-10-01"}


def test_heuristic_stream_duplicate_of_plaid_dropped():
    rows = [
        _stream("plaid", "a", "hope chapel", 600.0),
        _stream("heuristic", "a", "hope chapel saint", 600.0),   # similar merchant alone is insufficient -> keep
        _stream("heuristic", "b", "hope chapel", 600.0),         # other account -> keep
        _stream("plaid", "a", "netflix", 9.99),
        _stream("heuristic", "a", "spotify", 9.99),               # same price, different service -> keep
        _stream("heuristic", "a", "netflix", 11.49),              # different amount can be a distinct bill -> keep
    ]
    kept = [(r["source"], r["account_id"], r["merchant_name"]) for r in data._drop_duplicate_streams(rows)]
    assert ("heuristic", "a", "hope chapel saint") in kept
    assert ("heuristic", "b", "hope chapel") in kept
    assert ("heuristic", "a", "spotify") in kept
    assert ("heuristic", "a", "netflix") in kept
    assert not data._same_merchant("hope chapel", "hopechapel")
    assert not data._same_merchant("apple", "apple music")
    assert data._same_merchant("Amazon Prime", "amazon prime")
    nulls = [_stream("plaid", None, "gym", 30.0), _stream("heuristic", None, "gym", 30.0)]
    assert len(data._drop_duplicate_streams(nulls)) == 2


def test_stream_status_uses_own_sync_and_frequency():
    monthly = _stream("plaid", "a", "x", 5.0, due="2026-09-20")
    annual = _stream("plaid", "a", "y", 49.0, freq="ANNUALLY", due="2026-09-20")
    assert data._stream_status(monthly, "2026-10-11T00:00:00+00:00") == "possibly_cancelled"
    assert data._stream_status(monthly, "2026-09-30T00:00:00+00:00") == "active"   # that bank synced earlier
    assert data._stream_status(annual, "2026-10-11T00:00:00+00:00") == "active"    # 91-day grace
    assert data._stream_status(_stream("plaid", "a", "z", 1.0, due=None), "2026-10-11") == "due_date_unknown"


def test_investing_summary_payroll_and_bank():
    cfg = data.Config(db_path=Path("x"), ledger_path=Path("y"), gross_annual_salary=120000, paychecks_per_year=24,
                      payroll_contributions=[{"name": "401k", "per_paycheck": 100},
                                             {"name": "match", "paid_by": "employer", "per_paycheck": 50}])
    s = data.investing_summary(cfg, {"avg_monthly_invested": 100.0, "avg_monthly_net": 400.0})
    t = s["payroll_totals"]
    assert (t["your_contributions_per_month"], t["employer_match_per_month"], t["all_per_month"]) == (200, 100, 300)
    assert t["all_per_year"] == 3600
    assert s["total_retirement_and_investing_per_month"] == 400
    pg = s["pct_of_gross_base_salary"]
    assert pg["payroll_contributions_incl_employer_match"] == 3.0
    assert s["total_saved_and_invested_per_month"] == 700  # net already includes the 100 invested
    assert pg["everything_saved_and_invested"] == 7.0
    empty = data.investing_summary(cfg, {})
    assert empty["total_retirement_and_investing_per_month"] is None
    assert empty["pct_of_gross_base_salary"]["retirement_and_investing_incl_bank"] is None
    assert empty["payroll_totals"]["all_per_month"] == 300


def test_investing_summary_occasional_lump_sum_not_monthly():
    cfg = data.Config(db_path=Path("x"), ledger_path=Path("y"),
                      payroll_contributions=[{"name": "401k", "per_paycheck": 100}])
    months = [{"month": f"2026-0{i}", "complete": True, "invested": 600.0 if i == 1 else 0.0} for i in range(1, 7)]
    s = data.investing_summary(cfg, {"avg_monthly_invested": 100.0, "avg_monthly_net": 150.0}, months)
    assert s["bank_investing_pattern"] == "occasional"
    assert s["bank_investing_by_month"] == [{"month": "2026-01", "invested": 600.0}]
    assert s["from_bank_data_avg_per_month"] == {"invested_from_linked_accounts": 0.0, "take_home_not_spent": 150.0}
    assert s["total_retirement_and_investing_per_month"] == 200
    assert s["total_saved_and_invested_per_month"] == 350
    regular = [dict(m, invested=100.0) for m in months]
    assert data.investing_summary(cfg, {"avg_monthly_invested": 100.0, "avg_monthly_net": 150.0}, regular)["bank_investing_pattern"] == "regular"


def test_flow_override_rule_precedence_and_sign():
    rows = [t('override', '2026-05-01', 5, 'TRANSFER_OUT', name='Zelle Pat'),
            t('rule', '2026-05-02', 6, 'TRANSFER_OUT', name='Zelle Pat'),
            t('incompatible', '2026-05-03', -7, 'TRANSFER_IN', name='Zelle Pat')]
    rows[0].update(flow_override='internal', flow_rule='external_transfer_out')
    rows[1]['flow_rule'] = 'spending'
    rows[2]['flow_rule'] = 'investment'
    data.classify(rows, CFG)
    assert [r['flow'] for r in rows] == ['internal', 'spending', 'other_inflow']
    assert [r['flow_reason']['code'] for r in rows] == ['flow_override', 'flow_rule', 'plaid_transfer_category']
