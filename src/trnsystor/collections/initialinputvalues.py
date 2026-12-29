"""InitialInputValuesCollection module."""

from trnsystor.collections.variable import VariableCollection


class InitialInputValuesCollection(VariableCollection):
    """Subclass of :class:`VariableCollection` specific to Initial Input Values."""

    def __repr__(self):
        """Return repr(self)."""
        num_inputs = f"{self.size} Initial Input Values:\n"
        try:
            inputs = "\n".join(
                [f'"{key}": {value.value:~P}' for key, value in self.data.items()]
            )
        except ValueError:
            # ~P formatting (above) can fail on strings
            inputs = "\n".join(
                [f'"{key}": {value.value}' for key, value in self.data.items()]
            )
        return num_inputs + inputs

    def _to_deck(self):
        """Return deck representation of self."""
        from trnsystor.serialization.variables import serialize_initial_input_values

        return serialize_initial_input_values(self)
