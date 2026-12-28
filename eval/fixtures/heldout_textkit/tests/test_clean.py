from textkit.clean import to_snake


def test_to_snake():
    assert to_snake("Hello World") == "hello_world"
