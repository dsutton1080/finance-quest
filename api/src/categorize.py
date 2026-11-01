from __future__ import annotations

import re

# Plaid personal_finance_category primary codes (the full taxonomy).
PFC_PRIMARY: dict[str, str] = {
    "INCOME": "Income",
    "TRANSFER_IN": "Transfer In",
    "TRANSFER_OUT": "Transfer Out",
    "LOAN_PAYMENTS": "Loan Payments",
    "BANK_FEES": "Bank Fees",
    "ENTERTAINMENT": "Entertainment",
    "FOOD_AND_DRINK": "Food & Drink",
    "GENERAL_MERCHANDISE": "General Merchandise",
    "HOME_IMPROVEMENT": "Home Improvement",
    "MEDICAL": "Medical",
    "PERSONAL_CARE": "Personal Care",
    "GENERAL_SERVICES": "General Services",
    "OTHER": "Other",
    "GOVERNMENT_AND_NON_PROFIT": "Government & Non-Profit",
    "TRANSPORTATION": "Transportation",
    "TRAVEL": "Travel",
    "RENT_AND_UTILITIES": "Rent & Utilities",
}

UNCATEGORIZED = "UNCATEGORIZED"

# Payment-processor prefixes that obscure the real merchant.
_PROCESSOR_PREFIXES = re.compile(r"^(sq \*|paypal \*|pp\*|tst\*|py \*|apl\* ?)", re.IGNORECASE)
_TRAILING_REF = re.compile(r"\s+#?\d{2,}$")
_PUNCT = re.compile(r"[^\w\s]")
_WS = re.compile(r"\s+")


def normalize_merchant(raw: str | None) -> str:
    """Deterministic merchant key: lowercase, processor prefixes and trailing
    store/reference numbers stripped, punctuation removed, whitespace collapsed."""
    if not raw:
        return ""
    s = raw.strip().lower()
    s = _PROCESSOR_PREFIXES.sub("", s)
    s = _TRAILING_REF.sub("", s)
    s = _PUNCT.sub(" ", s)
    s = _WS.sub(" ", s).strip()
    return s


def effective_category(
    txn_override: str | None,
    merchant_rule: str | None,
    pfc_primary: str | None,
) -> tuple[str, str]:
    """Resolve a transaction's category. Returns (category, provenance) where
    provenance is one of 'override' | 'rule' | 'plaid' | 'none'."""
    if txn_override:
        return txn_override, "override"
    if merchant_rule:
        return merchant_rule, "rule"
    if pfc_primary:
        return pfc_primary, "plaid"
    return UNCATEGORIZED, "none"


def is_valid_category(code: str) -> bool:
    return code in PFC_PRIMARY or code == UNCATEGORIZED
