from recipes.models import Recipe
from recipes.scaling import scale_quantity, scale_recipe


def test_scale_quantity():
    assert scale_quantity(100, 2) == 200


def test_scale_recipe():
    assert scale_recipe(Recipe("x", 2, {"a": 1}), 3) == {"a": 3}
