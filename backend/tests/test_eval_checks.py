"""The evaluation grader must not be lenient: every way a plausible-looking model answer can be wrong has a test."""
import importlib.util, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("eval_checks", ROOT / "scripts/bench/eval_checks.py"); EC = importlib.util.module_from_spec(spec); spec.loader.exec_module(EC)
FX = ROOT / "eval/fixtures"
DEV = {t["id"]: t for t in json.load(open(ROOT / "eval/dev_tasks.json"))["tasks"]}
HELD = {t["id"]: t for t in json.load(open(ROOT / "eval/heldout_tasks.json"))["tasks"]}


def orig(fx, path): return (FX / fx / path).read_text()
def chg(path, content, op="modify"): return {"path": path, "op": op, "content": content}


def test_good_answers_pass_and_every_defect_class_fails():
    t = DEV["d02"]; base = orig(t["fixture"], "inventory/pricing.py")
    good = base + "\n\ndef bulk_discount(price, qty):\n    if qty >= 10:\n        return price * 0.9\n    return price\n"
    assert EC.grade(t, FX / t["fixture"], [chg("inventory/pricing.py", good)], "AWAITING_APPROVAL")[0]
    cases = {
        "syntax": base + "\ndef bulk_discount(price qty:\n",
        "duplicate": good + "\n\ndef bulk_discount(price, qty):\n    return price\n",
        "trivial": base + "\n\ndef bulk_discount(price, qty):\n    pass\n",
        "wrong arity": base + "\n\ndef bulk_discount(price):\n    return price * 0.9 if 10 else price\n",
        "missing": base,
        "damaged existing": good.replace("return price * (1 - pct / 100)", "return price"),
        "removed existing": good.replace("def with_tax(price, rate=0.2):\n    return price * (1 + rate)\n", ""),
    }
    for name, text in cases.items(): assert not EC.grade(t, FX / t["fixture"], [chg("inventory/pricing.py", text)], "AWAITING_APPROVAL")[0], name


def test_wrong_files_ops_and_states_fail():
    t = DEV["d02"]; base = orig(t["fixture"], "inventory/pricing.py"); good = base + "\n\ndef bulk_discount(price, qty):\n    return price * 0.9 if qty >= 10 else price\n"
    ok = [chg("inventory/pricing.py", good)]
    assert EC.grade(t, FX / t["fixture"], ok, "AWAITING_APPROVAL")[0]
    assert not EC.grade(t, FX / t["fixture"], ok + [chg("README.md", orig(t["fixture"], "README.md") + "x\n")], "AWAITING_APPROVAL")[0]       # extra file
    assert not EC.grade(t, FX / t["fixture"], ok, "COMPLETED")[0] and not EC.grade(t, FX / t["fixture"], ok, "FAILED")[0]
    assert not EC.grade(t, FX / t["fixture"], [chg("inventory/pricing.py", good, "add")], "AWAITING_APPROVAL")[0]


def test_text_files_may_not_lose_lines_and_multi_file_needs_both():
    t = DEV["d07"]; store = orig(t["fixture"], "inventory/store.py") + "\n    def count(self):\n        return len(self.items)\n"; readme = orig(t["fixture"], "README.md") + "\nUse `count()` to get the number of items.\n"
    both = [chg("inventory/store.py", store), chg("README.md", readme)]
    assert EC.grade(t, FX / t["fixture"], both, "AWAITING_APPROVAL")[0]
    assert not EC.grade(t, FX / t["fixture"], both[:1], "AWAITING_APPROVAL")[0]
    assert not EC.grade(t, FX / t["fixture"], [both[0], chg("README.md", "# Inventory\n\nUse `count()`.\n")], "AWAITING_APPROVAL")[0]          # README text lost


def test_default_value_changes_and_wrong_defaults():
    t = HELD["t03"]; base = orig(t["fixture"], "textkit/wrap.py")
    assert EC.grade(t, FX / t["fixture"], [chg("textkit/wrap.py", base.replace("width=40", "width=60"))], "AWAITING_APPROVAL")[0]
    assert not EC.grade(t, FX / t["fixture"], [chg("textkit/wrap.py", base.replace("width=40", "width=50"))], "AWAITING_APPROVAL")[0]
    assert not EC.grade(t, FX / t["fixture"], [chg("textkit/wrap.py", base)], "AWAITING_APPROVAL")[0]


def test_analysis_tasks_must_complete_without_changes_and_answer():
    t = DEV["d11"]; fx = FX / t["fixture"]
    assert EC.grade(t, fx, [], "COMPLETED", "It applies a discount and tax.")[0]
    assert not EC.grade(t, fx, [], "COMPLETED", "I did it.")[0]
    assert not EC.grade(t, fx, [chg("README.md", "x")], "COMPLETED", "discount")[0] and not EC.grade(t, fx, [], "FAILED", "discount")[0]


def test_task_sets_are_well_formed_and_disjoint():
    assert len(DEV) == 12 and len(HELD) == 24 and not set(DEV) & set(HELD)
    for ts in (DEV, HELD):
        for t in ts.values():
            assert (FX / t["fixture"]).is_dir()
            for p, op in t["expect_files"].items():
                assert (op == "add") != (FX / t["fixture"] / p).exists(), (t["id"], p)            # added files must not exist; modified files must
    assert not {t["fixture"] for t in DEV.values()} & {t["fixture"] for t in HELD.values()}          # held-out never shares a fixture with the tuning set


# ---- every task must be satisfiable: a hand-written reference answer for each held-out and dev task passes the grader (guards against impossible checks)
def _app(fx, p, add): return orig(fx, p).rstrip("\n") + "\n" + add
REF = {
 "h01": [("library/loans.py", lambda o: o + "\n    def count_active(self):\n        return sum(1 for l in self.loans if not l[\"returned\"])\n")],
 "h02": [("library/search.py", lambda o: o + "\n\ndef find_by_isbn(books, isbn):\n    for b in books:\n        if b.isbn == isbn:\n            return b\n    return None\n")],
 "h03": [("library/fees.py", lambda o: "def late_fee(days_late, rate=0.25):\n    if days_late <= 0:\n        return 0\n    return days_late * rate\n")],
 "h04": [("README.md", lambda o: o + "\n## Fees\n\n`late_fee` charges a daily rate (0.25 by default) for each day late.\n")],
 "h05": [("library/books.py", lambda o: o + "\n    def is_available(self):\n        return self.copies > 0\n")],
 "h06": [("library/fees.py", lambda o: o + "\n\ndef max_fee(days_late, cap=10.0):\n    return min(late_fee(days_late), cap)\n"), ("README.md", lambda o: o + "\n- `max_fee` caps the fee.\n")],
 "h07": [("library/cli.py", lambda o: o.replace('    sub.add_parser("loans")\n', '    sub.add_parser("loans")\n    od = sub.add_parser("overdue")\n    od.add_argument("today", type=int)\n').replace("    return 0", '    elif args.cmd == "overdue":\n        print(desk.overdue(args.today))\n    return 0'))],
 "h08": [("tests/test_search.py", lambda o: "from library.books import Book\nfrom library.search import find_by_author\n\n\ndef test_find_by_author_only_matches():\n    books = [Book(\"1\", \"A\", \"x\"), Book(\"2\", \"B\", \"y\")]\n    assert find_by_author(books, \"x\") == [books[0]]\n")],
 "h09": [("library/search.py", lambda o: o.replace("text in b.title", "text.lower() in b.title.lower()"))],
 "h10": [("library/loans.py", lambda o: o + "\n    def is_checked_out(self, isbn):\n        return any(l[\"isbn\"] == isbn and not l[\"returned\"] for l in self.loans)\n")],
 "h11": [("library/books.py", lambda o: o.replace("    copies: int = 1\n", "    copies: int = 1\n    year: int = 0\n")), ("library/search.py", lambda o: o + "\n\ndef find_by_year(books, year):\n    return [b for b in books if b.year == year]\n")],
 "t01": [("textkit/clean.py", lambda o: o + "\n\ndef collapse_newlines(text):\n    return re.sub(r\"\\n{3,}\", \"\\n\\n\", text)\n")],
 "t02": [("textkit/stats.py", lambda o: o + "\n\ndef unique_words(text):\n    return sorted(set(text.lower().split()))\n")],
 "t03": [("textkit/wrap.py", lambda o: o.replace("width=40", "width=60"))],
 "t04": [("README.md", lambda o: o + "\n## Installation\n\nInstall with `pip install -e .`.\n")],
 "t05": [("textkit/io.py", lambda o: o + "\n\ndef count_lines(path):\n    return len(read_lines(path))\n")],
 "t06": [("textkit/clean.py", lambda o: o + "\n\ndef to_kebab(text):\n    return re.sub(r\"\\s+\", \"-\", text.strip()).lower()\n"), ("README.md", lambda o: o + "\n- `to_kebab` makes kebab-case.\n")],
 "t07": [("textkit/cli.py", lambda o: o.replace("from .stats import word_count", "from .stats import unique_words, word_count").replace("    args = parser.parse_args(argv)", '    uniq = sub.add_parser("unique")\n    uniq.add_argument("path")\n    args = parser.parse_args(argv)').replace("    return 0", '    elif args.cmd == "unique":\n        print(unique_words("\\n".join(read_lines(args.path))))\n    return 0'))],
 "t08": [("textkit/constants.py", lambda o: "DEFAULT_WIDTH = 40\nMAX_LINE = 120\n")],
 "t09": [("textkit/stats.py", lambda o: o.replace("n=3", "n=5"))],
 "t10": [("tests/test_stats.py", lambda o: "from textkit.stats import word_count\n\n\ndef test_word_count():\n    assert word_count('a b c') == 3\n")],
 "t11": [("textkit/stats.py", lambda o: o + "\n\ndef char_count(text):\n    return len(text)\n"), ("textkit/__init__.py", lambda o: o + "from .stats import char_count\n")],
}
REF.update({
 "d01": [("inventory/store.py", lambda o: o + "\n    def remove_item(self, sku):\n        return self.items.pop(sku)\n")],
 "d02": [("inventory/pricing.py", lambda o: o + "\n\ndef bulk_discount(price, qty):\n    return price * 0.9 if qty >= 10 else price\n")],
 "d03": [("inventory/pricing.py", lambda o: o.replace("return price * (1 + rate)", "return round(price * (1 + rate), 2)"))],
 "d04": [("README.md", lambda o: o + "\n## Usage\n\nRun `list` to show items and `value` to print the total value.\n")],
 "d05": [("inventory/models.py", lambda o: o + "\n    def total(self):\n        return self.price * self.qty\n")],
 "d06": [("inventory/report.py", lambda o: o + "\n\ndef format_total(store):\n    return f\"Total value: {store.total_value():.2f}\"\n")],
 "d07": [("inventory/store.py", lambda o: o + "\n    def count(self):\n        return len(self.items)\n"), ("README.md", lambda o: o + "\nUse `count()` for the number of items.\n")],
 "d08": [("inventory/cli.py", lambda o: o.replace('    sub.add_parser("value")\n', '    sub.add_parser("value")\n    sub.add_parser("low")\n').replace("    return 0", '    elif args.cmd == "low":\n        print(store.low_stock())\n    return 0'))],
 "d09": [("tests/test_pricing.py", lambda o: "from inventory.pricing import apply_discount\n\n\ndef test_apply_discount():\n    assert apply_discount(100, 10) == 90\n")],
 "d10": [("inventory/store.py", lambda o: o.replace("threshold=5", "threshold=3"))],
 "d12": [("inventory/report.py", lambda o: o + "\n\ndef format_low(store, threshold=5):\n    return \"\\n\".join(format_row(i) for i in store.low_stock(threshold))\n")],
})


def test_a_reference_answer_exists_for_every_editing_task_and_passes():
    for ts in (DEV, HELD):
        for tid, t in ts.items():
            if not t["expect_files"]: continue
            fx = FX / t["fixture"]; changes = []
            for path, fn in REF[tid]:
                before = (fx / path).read_text() if (fx / path).exists() else ""
                changes.append(chg(path, fn(before), "modify" if (fx / path).exists() else "add"))
            ok, why = EC.grade(t, fx, changes, "AWAITING_APPROVAL")
            assert ok, (tid, why)
            if len(t["checks"]) > 0 and t["category"] in ("add_function", "add_method", "modify"):          # and a lazy answer for each fails
                lazy = [chg(c["path"], (fx / c["path"]).read_text() if (fx / c["path"]).exists() else "", c["op"]) for c in changes]
                assert not EC.grade(t, fx, lazy, "AWAITING_APPROVAL")[0], ("lazy answer passed", tid)
    for tid in ("d11", "h12", "t12"):
        t = {**DEV, **HELD}[tid]; assert t["expect_files"] == {} and EC.grade(t, FX / t["fixture"], [], "COMPLETED", "rate days count common tuple list discount tax 0.25")[0]


# ---- round 2: fresh fixture and tasks written after the first held-out run and before any run on them
R2 = {t["id"]: t for t in json.load(open(ROOT / "eval/round2_tasks.json"))["tasks"]}
R2FX = "round2_recipes"


def _r2_reference():
    o = lambda p: orig(R2FX, p)
    return {
        "r01": [chg("recipes/pantry.py", o("recipes/pantry.py") + "\n    def remove(self, ingredient, amount):\n        self.stock[ingredient] = max(0, self.stock.get(ingredient, 0) - amount)\n")],
        "r02": [chg("recipes/scaling.py", o("recipes/scaling.py") + "\n\ndef halve(quantity):\n    return scale_quantity(quantity, 0.5)\n")],
        "r03": [chg("recipes/scaling.py", o("recipes/scaling.py").replace("places=1", "places=2"))],
        "r04": [chg("README.md", o("README.md") + "\n## Pantry\n\n`can_make` checks whether every ingredient of a recipe is in stock.\n")],
        "r05": [chg("recipes/models.py", o("recipes/models.py") + "\n    def total_quantity(self):\n        return sum(self.ingredients.values())\n")],
        "r06": [chg("recipes/shopping.py", o("recipes/shopping.py") + "\n\ndef is_empty(items):\n    return len(items) == 0\n"), chg("README.md", o("README.md") + "\nUse `is_empty` to test a shopping list.\n")],
        "r07": [chg("recipes/cli.py", o("recipes/cli.py").replace("from .scaling import scale_recipe", "from .pantry import Pantry\nfrom .scaling import scale_recipe\nfrom .shopping import missing_items")
                    .replace("    args = parser.parse_args(argv)", "    mi = sub.add_parser(\"missing\")\n    mi.add_argument(\"name\")\n    args = parser.parse_args(argv)")
                    .replace("    return 0\n", "    elif args.cmd == \"missing\":\n        print(missing_items(Pantry(), BOOK[args.name]))\n    return 0\n", 1))],
        "r08": [chg("tests/test_pantry.py", "from recipes.pantry import Pantry\n\n\ndef test_amount_after_add():\n    p = Pantry()\n    p.add('egg', 3)\n    assert p.amount('egg') == 3\n", "add")],
        "r09": [chg("recipes/shopping.py", o("recipes/shopping.py").replace('f"- {name}: {qty}"', 'f"- {name} ({qty})"'))],
        "r10": [chg("recipes/models.py", o("recipes/models.py") + "\n    def scaled(self, factor):\n        return Recipe(self.name, self.servings * factor, {k: v * factor for k, v in self.ingredients.items()})\n")],
        "r11": [chg("recipes/models.py", o("recipes/models.py").replace("    ingredients: dict = field(default_factory=dict)\n", "    ingredients: dict = field(default_factory=dict)\n    calories: int = 0\n")),
                chg("recipes/scaling.py", o("recipes/scaling.py") + "\n\ndef total_calories(recipes):\n    return sum(r.calories for r in recipes)\n")],
    }


def test_round2_tasks_are_wellformed_disjoint_and_have_passing_reference_answers_and_failing_noops():
    assert len(R2) == 12 and not (set(R2) & set(DEV)) and not (set(R2) & set(HELD))
    assert {t["fixture"] for t in R2.values()} == {R2FX} and R2FX not in {t["fixture"] for t in list(DEV.values()) + list(HELD.values())}
    ref = _r2_reference()
    for tid, changes in ref.items():
        t = R2[tid]; ok, why = EC.grade(t, FX / R2FX, changes, "AWAITING_APPROVAL")
        assert ok, (tid, why)
        noop = [chg(c["path"], orig(R2FX, c["path"]) if c["op"] == "modify" else "", c["op"]) for c in changes]
        assert not EC.grade(t, FX / R2FX, noop, "AWAITING_APPROVAL")[0], ("no-op passes", tid)
    assert EC.grade(R2["r12"], FX / R2FX, [], "COMPLETED", "shopping.py builds a shopping list of missing items")[0]
    assert not EC.grade(R2["r12"], FX / R2FX, [], "COMPLETED", "it does something")[0]


# ---- round 3: written before any run, used once on the final code
R3 = {t["id"]: t for t in json.load(open(ROOT / "eval/round3_tasks.json"))["tasks"]}
R3FX = "round3_tasklog"


def _r3_reference():
    o = lambda p: orig(R3FX, p)
    return {
        "q01": [chg("tasklog/store.py", o("tasklog/store.py") + "\n    def count_done(self):\n        return sum(1 for t in self.tasks.values() if t.done)\n")],
        "q02": [chg("tasklog/timeutil.py", o("tasklog/timeutil.py") + "\n\ndef to_minutes(hours):\n    return hours * 60\n")],
        "q03": [chg("tasklog/reports.py", o("tasklog/reports.py").replace('"\\n".join', '" | ".join'))],
        "q04": [chg("README.md", o("README.md") + "\n## Time logging\n\n`Task.log` adds minutes to a task and `format_duration` shows them as hours and minutes.\n")],
        "q05": [chg("tasklog/models.py", o("tasklog/models.py") + "\n    def reopen(self):\n        self.done = False\n")],
        "q06": [chg("tasklog/reports.py", o("tasklog/reports.py") + "\n\ndef total_minutes(tasks):\n    return sum(t.minutes for t in tasks)\n"), chg("README.md", o("README.md") + "\nUse `total_minutes` for a total.\n")],
        "q07": [chg("tasklog/cli.py", o("tasklog/cli.py").replace("    args = parser.parse_args(argv)", "    sub.add_parser(\"open\")\n    args = parser.parse_args(argv)").replace("    return 0\n", "    elif args.cmd == \"open\":\n        print(render(STORE.open_tasks()))\n    return 0\n", 1))],
        "q08": [chg("tests/test_timeutil.py", "from tasklog.timeutil import format_duration\n\n\ndef test_format_duration():\n    assert format_duration(75) == '1h15m'\n", "add")],
        "q09": [chg("tasklog/reports.py", o("tasklog/reports.py").replace("({task.minutes} min)", "({task.minutes / 60:.1f} h)"))],
        "q10": [chg("tasklog/store.py", o("tasklog/store.py").replace("MAX_TITLE = 80\n", "MAX_TITLE = 80\nDEFAULT_LIMIT = 10\n"))],
        "q11": [chg("tasklog/models.py", o("tasklog/models.py").replace("    done: bool = False\n", "    done: bool = False\n    priority: int = 0\n")),
                chg("tasklog/reports.py", o("tasklog/reports.py") + "\n\ndef by_priority(tasks):\n    return sorted(tasks, key=lambda t: t.priority, reverse=True)\n")],
    }


def test_round3_tasks_are_wellformed_disjoint_and_have_passing_reference_answers_and_failing_noops():
    assert len(R3) == 12 and not (set(R3) & (set(DEV) | set(HELD) | set(R2)))
    assert {t["fixture"] for t in R3.values()} == {R3FX} and R3FX not in {t["fixture"] for t in list(DEV.values()) + list(HELD.values()) + list(R2.values())}
    for tid, changes in _r3_reference().items():
        t = R3[tid]; ok, why = EC.grade(t, FX / R3FX, changes, "AWAITING_APPROVAL"); assert ok, (tid, why)
        noop = [chg(c["path"], orig(R3FX, c["path"]) if c["op"] == "modify" else "", c["op"]) for c in changes]
        assert not EC.grade(t, FX / R3FX, noop, "AWAITING_APPROVAL")[0], ("no-op passes", tid)
    assert EC.grade(R3["q12"], FX / R3FX, [], "COMPLETED", "TaskStore keeps tasks in a dict")[0] and not EC.grade(R3["q12"], FX / R3FX, [], "COMPLETED", "it does something")[0]
