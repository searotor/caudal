"""Nobody can give a movement, a rule or a planned item a category that only adds up its
subcategories (SPEC 16.2.2, criterion 2.b).

The code of `app` is read looking for every function that writes a `category_id`. Each one is
listed here with the check it goes through, or with the reason why it does not need one. A new
writer makes this test fail until it is listed, and one that loses its check does too.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
MODELS = {"Movement", "CategoryRule", "PlannedItem"}
# a function that names one of these may write a row through a dictionary
ROWS = MODELS | {"MovementInput", "PlannedItemInput", "RuleInput"}
CHECKS = {"require_assignable", "assignable_category_ids", "rule_matcher"}

# writer -> function of the same file whose code has the check
CHECKED = {
    "cashflow/categories.py:set_category": "set_category",
    "cashflow/categories.py:release_to_rules": "release_to_rules",
    "cashflow/categories.py:bulk_confirm": "_compute",
    "cashflow/categories.py:_add_rule": "_spec",
    "cashflow/categories.py:update_rule": "_spec",
    "cashflow/categories.py:create_rule_and_apply": "_spec",
    "cashflow/suggestions.py:_apply": "_apply",
    "forecast/service.py:_new_item": "_check_input",
    "forecast/service.py:update_item": "_check_input",
}
# writer -> why it has no check of its own
OTHERS = {
    "cashflow/categories.py:_first_child": "to a subcategory it has just seen active",
    "imports/writer.py:_movements": "what `propose_categories` proposed (checked below)",
    "imports/manual.py:create": "`MovementInput` has no category",
    "imports/manual.py:create_transfer": "`MovementInput` has no category",
    "imports/manual.py:update": "`MovementInput` has no category; it only removes one",
    "imports/match_store.py:_apply_transfer": "it only removes the category",
    "imports/match_store.py:_set_category": "undo: gives back the one there was",
    "imports/match_store.py:_insert_absorbed": "undo: gives back the one there was",
    "imports/opening_move.py:restore_openings": "undo: gives back the one there was",
}


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _writes(function: ast.AST) -> bool:
    nodes = list(ast.walk(function))
    calls = [n for n in nodes if isinstance(n, ast.Call)]
    for node in nodes:
        targets = node.targets if isinstance(node, ast.Assign) else []
        flat = [x for t in targets for x in (t.elts if isinstance(t, ast.Tuple) else [t])]
        if any(isinstance(t, ast.Attribute) and t.attr == "category_id" for t in flat):
            return True
    names = {_name(n) for n in nodes if isinstance(n, ast.expr)}
    for call in calls:
        given = {k.arg for k in call.keywords}  # `None`: from a dictionary
        if _name(call.func) in MODELS and given & {"category_id", None}:
            return True
        if _name(call.func) == "values" and "category_id" in given:
            return True
        if names & ROWS and (
            _name(call.func) == "setattr" or (_name(call.func) == "values" and None in given)
        ):
            return True
    if any(_name(c.func) in ("insert", "update") and c.args for c in calls):
        keys = [k for n in nodes if isinstance(n, ast.Dict) for k in n.keys]
        return any(isinstance(k, ast.Constant) and k.value == "category_id" for k in keys)
    return False


def _functions() -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    for path in sorted(APP.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                yield f"{path.relative_to(APP).as_posix()}:{node.name}", node


def test_every_writer_of_a_category_is_known() -> None:
    found = {name for name, node in _functions() if _writes(node)}
    assert found - CHECKED.keys() - OTHERS.keys() == set(), "a new writer of `category_id`"
    assert (CHECKED.keys() | OTHERS.keys()) - found == set(), "it no longer writes a category"


def test_every_writer_that_has_to_check_does() -> None:
    code = {name: {_name(n) for n in ast.walk(node) if isinstance(n, ast.expr)}
            for name, node in _functions()}  # fmt: skip
    for writer, checker in CHECKED.items():
        file = writer.split(":")[0]
        assert code[f"{file}:{checker}"] & CHECKS, writer
        if checker != writer.split(":")[1]:  # and it calls the function that checks
            assert checker in code[writer], writer
    assert {"rule_matcher", "assignable_category_ids"} <= code[
        "imports/categorize_rows.py:propose_categories"
    ]
    assert "assignable_category_ids" in code["imports/service.py:_apply_decisions"]


def test_the_search_finds_each_form_of_writing() -> None:
    forms = (
        "mv.category_id = x",
        "mv.category_id, y = x, 1",
        "m.Movement(category_id=x)",
        "m.PlannedItem(**values)",
        "update(m.Movement).values(category_id=x)",
        "update(m.Movement).values(**values)",
        "session.execute(insert(m.Movement), [{'category_id': x}])",
        "for k, v in PlannedItemInput().items():\n        setattr(row, k, v)",
    )
    for form in forms:
        assert _writes(ast.parse(f"def f():\n    {form}")), form
    assert not _writes(ast.parse("def f():\n    return {'category_id': row.category_id}"))
