# recipes

A tiny recipe toolkit: a `Recipe` model, a `Pantry` of ingredient stock, scaling helpers, a shopping-list builder and a command line.

## Usage

```
python -m recipes.cli list
python -m recipes.cli scale NAME FACTOR
```

## Modules

* `recipes/models.py` - the `Recipe` dataclass.
* `recipes/pantry.py` - `Pantry`, a stock of ingredients.
* `recipes/scaling.py` - quantity scaling.
* `recipes/shopping.py` - shopping lists.
