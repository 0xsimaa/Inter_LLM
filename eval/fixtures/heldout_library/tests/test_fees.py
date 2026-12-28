from library.fees import late_fee


def test_late_fee():
    assert late_fee(4) == 1.0
