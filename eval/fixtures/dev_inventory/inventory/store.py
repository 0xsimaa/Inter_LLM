from .models import Item


class Store:
    def __init__(self):
        self.items = {}

    def add_item(self, item: Item):
        if item.sku in self.items:
            raise ValueError("duplicate sku")
        self.items[item.sku] = item

    def get(self, sku):
        return self.items.get(sku)

    def total_value(self):
        return sum(i.price * i.qty for i in self.items.values())

    def low_stock(self, threshold=5):
        return [i for i in self.items.values() if i.qty < threshold]
