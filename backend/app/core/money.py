"""Money helpers. All amounts are integer paise; rates are basis points (1% = 100 bps)."""


def bps(amount: int, rate_bps: int) -> int:
    """amount × rate, rounded half-up to whole paise."""
    return (amount * rate_bps + 5000) // 10000


def included_tax(gross: int, rate_bps: int) -> int:
    """GST contained in a tax-inclusive amount."""
    if rate_bps <= 0 or gross <= 0:
        return 0
    return (gross * rate_bps + (10000 + rate_bps) // 2) // (10000 + rate_bps)


def rupees(paise: int) -> str:
    """₹1,234 or ₹1,234.50 for display in emails and messages."""
    return f"₹{paise / 100:,.2f}".replace(".00", "")
