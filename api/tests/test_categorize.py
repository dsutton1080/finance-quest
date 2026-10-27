from src.categorize import UNCATEGORIZED, effective_category, is_valid_category, normalize_merchant


def test_normalize_processor_prefixes():
    assert normalize_merchant("SQ *COFFEE SHOP #123") == "coffee shop"
    assert normalize_merchant("PAYPAL *SPOTIFY") == "spotify"
    assert normalize_merchant("APL* ITUNES.COM/BILL") == "itunes com bill"


def test_normalize_trailing_refs_and_case():
    assert normalize_merchant("NETFLIX.COM 8884429") == "netflix com"
    assert normalize_merchant("  Amazon Mktp  US ") == "amazon mktp us"
    assert normalize_merchant(None) == ""


def test_effective_category_precedence():
    assert effective_category("TRAVEL", "FOOD_AND_DRINK", "ENTERTAINMENT") == ("TRAVEL", "override")
    assert effective_category(None, "FOOD_AND_DRINK", "ENTERTAINMENT") == ("FOOD_AND_DRINK", "rule")
    assert effective_category(None, None, "ENTERTAINMENT") == ("ENTERTAINMENT", "plaid")
    assert effective_category(None, None, None) == (UNCATEGORIZED, "none")


def test_category_validation():
    assert is_valid_category("FOOD_AND_DRINK")
    assert is_valid_category(UNCATEGORIZED)
    assert not is_valid_category("PIZZA_MONEY")
