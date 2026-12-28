from shop.cart import Cart


def test_total():
    c = Cart()
    c.add("pen", 2.0, 3)
    assert c.total() == 6.0
