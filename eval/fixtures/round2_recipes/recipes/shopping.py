def missing_items(pantry, recipe):
    out = {}
    for ingredient, needed in recipe.ingredients.items():
        short = needed - pantry.amount(ingredient)
        if short > 0:
            out[ingredient] = short
    return out


def format_list(items):
    return "\n".join(f"- {name}: {qty}" for name, qty in sorted(items.items()))
