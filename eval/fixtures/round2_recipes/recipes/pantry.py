class Pantry:
    def __init__(self):
        self.stock = {}

    def add(self, ingredient, amount):
        self.stock[ingredient] = self.stock.get(ingredient, 0) + amount

    def amount(self, ingredient):
        return self.stock.get(ingredient, 0)

    def can_make(self, recipe):
        return all(self.amount(i) >= q for i, q in recipe.ingredients.items())
