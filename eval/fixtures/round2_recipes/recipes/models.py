from dataclasses import dataclass, field


@dataclass
class Recipe:
    name: str
    servings: int = 2
    ingredients: dict = field(default_factory=dict)

    def ingredient_count(self):
        return len(self.ingredients)

    def has(self, ingredient):
        return ingredient in self.ingredients
