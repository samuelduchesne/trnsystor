"""Parameter module."""

from trnsystor.collections.variable import VariableCollection
from trnsystor.statement import Equation


class ParameterCollection(VariableCollection):
    """Subclass of :class:`VariableCollection` specific to Parameters."""

    def __setitem__(self, key, value):
        """Replace the named slot even when assigning an equation by index."""
        if isinstance(key, int) and isinstance(value, Equation):
            key = list(self.data)[key]
        super().__setitem__(key, value)

    def __repr__(self):
        """Return repr(self)."""
        num_inputs = f"{self.size} Parameters:\n"
        inputs = "\n".join(
            [f'"{key}": {self._format_value(v)}' for key, v in self.data.items()]
        )
        return num_inputs + inputs

    def _to_deck(self):
        """Return deck representation of self."""
        from trnsystor.serialization.variables import serialize_parameters

        return serialize_parameters(self)

    @property
    def size(self):
        """Return the number of parameters written to the deck."""
        return sum(
            isinstance(param, Equation) or not param._is_question
            for param in self.values()
        )
