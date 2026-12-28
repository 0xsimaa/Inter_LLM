class Cart:
    def __init__(self):
        self.items = {}

    def add(self, name, price, qty=1):
        old_price, old_qty = self.items.get(name, (price, 0))
        self.items[name] = (price, old_qty + qty)

    def total(self):
        return sum(price * qty for price, qty in self.items.values())
