"""OutputCollection module."""

from trnsystor.collections.variable import VariableCollection


class OutputCollection(VariableCollection):
    """Subclass of :class:`VariableCollection` specific to Outputs.

    Hint:
        Iterating over `OutputCollection` will not return the cycle
        ``questions`` (e.g. the number of nodes in a tank). A question can still be
        accessed by name to modify the number of outputs.
    """

    def __repr__(self):
        """Return repr(self)."""
        num_inputs = f"{self.size} Outputs:\n"
        inputs = "\n".join(
            [f'"{key}": {value.value:~P}' for key, value in self.data.items()]
        )
        return num_inputs + inputs

    def __iter__(self):
        """Iterate over outputs except questions."""
        return iter({k: v for k, v in self.data.items() if not v._is_question})

    @property
    def size(self):
        """Return the number of outputs excluding questions."""
        return len(list(self))
