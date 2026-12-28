def scale_quantity(quantity, factor):
    return quantity * factor


def scale_recipe(recipe, factor):
    return {name: scale_quantity(q, factor) for name, q in recipe.ingredients.items()}


def round_quantity(quantity, places=1):
    return round(quantity, places)
