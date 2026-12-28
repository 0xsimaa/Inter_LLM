from inventory.models import Item
from inventory.store import Store


def test_total_value():
    s = Store()
    s.add_item(Item("a", "Apple", 2.0, 3))
    assert s.total_value() == 6.0
