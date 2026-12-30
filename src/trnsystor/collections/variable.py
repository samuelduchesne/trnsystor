"""VariableCollection module."""

import collections

from trnsystor.quantity import Quantity
from trnsystor.statement import Constant, Equation
from trnsystor.typevariable import TypeVariable
from trnsystor.utils import _parse_value, standardize_name


class VariableCollection(collections.UserDict):
    """A collection of :class:`VariableType` as a dict.

    Handles getting and setting variable values.

    Hint:
        A cycle ``question`` (e.g. the number of variables printed by Type15) is not
        a variable of the component: iterating, counting, indexing by position and
        slicing ignore it. It can only be accessed by name, to modify the number of
        variables: `.inputs["How_many_variables_are_to_be_printed_by_this_component_"]`.
    """

    def __iter__(self):
        """Iterate over variables except questions."""
        # A slot can hold something else than a TypeVariable (e.g. an Equation).
        return iter(
            {
                k: v
                for k, v in self.data.items()
                if not getattr(v, "_is_question", False)
            }
        )

    def __len__(self):
        """Return the number of variables excluding questions."""
        return sum(1 for _ in self)

    def _lookup(self, key):
        """Return the variable at `key`: a name, or a position excluding questions."""
        return self.data[key] if isinstance(key, str) else list(self.values())[key]

    def update(self, other=(), /, **kwargs):
        """Update from `other`, questions included."""
        if isinstance(other, VariableCollection):
            other = other.data
        super().update(other, **kwargs)

    def __getattr__(self, key):
        """Get attribute."""
        if key.startswith("_"):
            raise AttributeError(key)
        if isinstance(key, int):
            value = list(self.data.values())[key]
        else:
            value = super().__getitem__(key)
        return value

    def __getitem__(self, key):
        """Get item."""
        if isinstance(key, int | slice):
            return self._lookup(key)
        return super().__getitem__(key)

    def __setattr__(self, key, value):
        """Set attribute."""
        if isinstance(value, dict):
            super().__setattr__(key, value)
        else:
            self.__setitem__(key, value)

    def __setitem__(self, key, value):
        """Set item."""
        if isinstance(value, TypeVariable):
            """if a TypeVariable is given, simply set it"""
            super().__setitem__(key, value)
        elif isinstance(value, int | float | str):
            """a str, float, int, etc. is passed"""
            existing = self._lookup(key)
            value = _parse_value(
                value, existing.type, existing.unit, (existing.min, existing.max)
            )
            existing.__setattr__("value", value)
            self._invalidate_model_cache(existing)
        elif isinstance(value, Quantity):
            existing_q = self._lookup(key)
            target_units = (
                existing_q.value.units
                if isinstance(existing_q.value, Quantity)
                else None
            )
            new_val = value.to(target_units) if target_units is not None else value
            existing_q.__setattr__("value", new_val)
            self._invalidate_model_cache(existing_q)
        elif isinstance(value, Equation | Constant):
            self[key].__setattr__("value", value)
        else:
            raise TypeError(
                f"Cannot set a value of type {type(value)} in this VariableCollection"
            )

    @staticmethod
    def _invalidate_model_cache(var):
        """Invalidate the parent model's property cache after a value change."""
        if (
            hasattr(var, "model")
            and var.model is not None
            and hasattr(var.model, "_invalidate_cache")
        ):
            var.model._invalidate_cache(var)

    @staticmethod
    def _format_value(var):
        """Return the value of `var` for display, or its name if it is a symbol."""
        value = var if isinstance(var, Equation) else var.value
        if isinstance(value, Equation | Constant):
            return value.name
        return f"{value:~P}" if isinstance(value, Quantity) else f"{value}"

    def __str__(self) -> str:
        """Return Deck representation."""
        return self._to_deck()

    def _to_deck(self) -> str:
        """Return deck representation of self."""
        return ""

    @classmethod
    def from_dict(cls, dictionary):
        """Return VariableCollection from dict.

        Sets also the class attribute using ``named_key``.
        Precomputes ``_idx`` on each variable for O(1) index lookups.
        """
        item = cls()
        for idx, key in enumerate(dictionary):
            var = dictionary[key]
            var._idx = idx  # precompute index
            named_key = standardize_name(var.name)
            item.__setitem__(named_key, var)
            setattr(item, named_key, var)
        return item

    @property
    def size(self):
        """The number of variables in the collection, excluding questions."""
        return len(self)
