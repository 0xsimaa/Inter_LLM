def apply_discount(price, pct):
    return price * (1 - pct / 100)


def with_tax(price, rate=0.2):
    return price * (1 + rate)
