from dataclasses import dataclass


@dataclass
class Item:
    sku: str
    name: str
    price: float
    qty: int = 0

    def label(self):
        return f"{self.sku}: {self.name}"
