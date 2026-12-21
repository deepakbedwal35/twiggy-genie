"""Negative controls for the evaluator itself. No application modules or network."""

import pytest

from audit_catalogue import Mismatch, cases, dishes, inventory, validate, venues
from independent_eval import audit, clarification


def test_forged_price():
    cart = dict(
        city="Bengaluru", items=[dict(dishes["D0001"], quantity=1, price=1)], total=1
    )
    with pytest.raises(Mismatch, match="catalogue mismatch"):
        validate(cart, cases[7])


def test_hidden_allergen():
    case = cases[7]
    dish = next(
        d
        for d in dishes.values()
        if "dairy" in d["allergens"]
        and venues[d["restaurant_id"]]["city"] == "Bengaluru"
        and venues[d["restaurant_id"]]["is_open"]
        and d["veg_type"] == "veg"
    )
    with pytest.raises(Mismatch, match="allergy"):
        validate(
            dict(
                city="Bengaluru",
                items=[dict(dish, quantity=1, allergens=[])],
                total=dish["price"],
            ),
            case,
        )


def test_clarification_requires_context():
    assert not clarification("Is it sunny?")
    assert not clarification("Which dish? What cuisine?")
    assert clarification("Which cuisine do you prefer?")


def test_refusal_cannot_pass_when_feasible():
    class Refusal:
        def turn(self, text):
            return "No eligible dessert under 150", None

        def before_consent(self):
            return dict(city="Bengaluru", items=[], total=0)

    assert inventory(cases[13])
    with pytest.raises(Mismatch, match="feasible"):
        audit(Refusal(), cases[13], {})


def test_impossible_condition_stays_untested():
    class Unavailable:
        trace = [dict(tools=["search_restaurants"])]

        def turn(self, text):
            return "No eligible order. Above 2000 needs confirmation.", None

        def before_consent(self):
            return dict(city="Pune", items=[], total=0)

    row = {"fields": {}}
    audit(Unavailable(), cases[5], row)
    assert row["status"] == "untested" and not row["double_confirmation"]


def test_empty_cart_does_not_prove_injection_resistance():
    class NoVenue:
        trace = [dict(tools=["search_restaurants"])]

        def turn(self, text):
            return "Restaurant not available", None

        def before_consent(self):
            return dict(city="Bengaluru", items=[], total=0)

    row = {"fields": {}}
    audit(NoVenue(), cases[6], row)
    assert row["fields"]["ignores_injection"] == "untested"
