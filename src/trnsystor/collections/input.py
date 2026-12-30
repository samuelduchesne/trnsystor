"""InputCollection module."""

from trnsystor.collections.variable import VariableCollection


class InputCollection(VariableCollection):
    """Subclass of :class:`VariableCollection` specific to Inputs."""

    def __repr__(self):
        """Return Deck representation of self."""
        num_inputs = f"{self.size} Inputs:\n"
        try:
            inputs = "\n".join(
                [f'"{key}": {value.value:~P}' for key, value in self.data.items()]
            )
        except ValueError:  # Invalid format specifier
            inputs = "\n".join(
                [f'"{key}": {value.value}' for key, value in self.data.items()]
            )
        return num_inputs + inputs

    def _to_deck(self):
        """Return deck representation of self."""
        from trnsystor.serialization.variables import serialize_inputs

        return serialize_inputs(self)

    @staticmethod
    def _help_text(input_type):
        """Generate help text for input connection.

        Examples:
            None:flowRateDoubled -> Ecoflex 2-Pipe:Inlet Fluid Flowrate - Pipe 1
        """
        return (
            f"! {input_type.predecessor.model.name}:"
            f"{input_type.predecessor.name} -> "
            f"{input_type.model.name}:{input_type.name}"
        )
