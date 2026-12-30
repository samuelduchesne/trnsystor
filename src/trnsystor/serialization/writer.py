"""Top-level Deck serializer."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from trnsystor.deck import Deck


def serialize_deck(obj: Deck) -> str:
    """Return deck string representation of a Deck object."""
    from trnsystor.statement import End
    from trnsystor.trnsysmodel import TrnsysModel

    end = obj.control_cards.__dict__.get("end", End())
    cc = str(obj.control_cards)

    # Inputs named by the NOCHECK statement must be declared by their unit
    min_inputs: dict[int, int] = {}
    if obj.control_cards.nocheck:
        for input in obj.control_cards.nocheck.inputs:
            unit = input.model.unit_number
            min_inputs[unit] = max(min_inputs.get(unit, 0), input.one_based_idx)

    models = "\n\n".join(
        [
            model._to_deck(min_inputs.get(model.unit_number, 0))
            if isinstance(model, TrnsysModel)
            else model._to_deck()
            for model in obj.models
        ]
    )

    styles = (
        "\n*!LINK_STYLE\n"
        + "".join(
            map(
                str,
                list(
                    itertools.chain.from_iterable(
                        [model.studio.link_styles.values() for model in obj.models]
                    )
                ),
            )
        )
        + "*!LINK_STYLE_END"
    )

    end_str = end._to_deck()
    return "\n".join([cc, models, end_str]) + styles
