"""DerivativesCollection module."""

from trnsystor.collections.variable import VariableCollection


class DerivativesCollection(VariableCollection):
    """Subclass of :class:`VariableCollection` specific to Derivatives.

    Hint:
        Iterating over `DerivativesCollection` will not return the cycle
        ``questions`` (e.g. the number of nodes in a tank). A question can still be
        accessed by name to modify the number of derivatives.
    """

    def __repr__(self):
        """Return repr(self)."""
        num_inputs = f"{self.size} Inputs:\n"
        inputs = "\n".join(
            [f'"{key}": {value.value:~P}' for key, value in self.data.items()]
        )
        return num_inputs + inputs

    def __iter__(self):
        """Iterate over derivatives except questions."""
        return iter({k: v for k, v in self.data.items() if not v._is_question})

    def _to_deck(self):
        """Return deck representation of self."""
        from trnsystor.serialization.variables import serialize_derivatives

        return serialize_derivatives(self)

    @property
    def size(self):
        """Return the number of derivatives excluding questions."""
        return len(list(self))
