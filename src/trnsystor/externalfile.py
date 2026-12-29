"""ExternalFile module."""

from __future__ import annotations

import numbers
import operator
from pathlib import Path
from typing import Any

from bs4 import Tag

from trnsystor.quantity import Quantity


class ExternalFile:
    """ExternalFile class.

    The External File Specification allows the user to associate a TRNSYS parameter (
    typically a logical unit) with an external file through the use of the TRNSYS
    ASSIGN, FILES, or DESIGNATE statements. This feature allows the author to
    describe a question that will be asked in the assembly window. If the ASSIGN
    statement is used, a parameter has to be associated with this external file to
    define its FORTRAN logical unit number. For example, "Which file contains the
    meteorological information?" When the input file is generated, it will contain a
    TRNSYS ASSIGN statement with the answer to the question and the value of the
    associated parameter. If the user would instead rather use the DESIGNATE input
    file keyword for their component (please see more information in the TRNEdit
    manual), the "Designate" checkbox will have to be clicked.
    """

    def __init__(
        self, question, default, answers, parameter, designate, file_counter=None
    ):
        """Initialize object from arguments.

        Args:
            question (str): Question to ask.
            default (str): Default answer.
            answers (list of str): List of possible answers.
            parameter (str or None): The name of the parameter associated with
                the external file, if any.
            designate (bool): If True, the external files are assigned to
                logical unit numbers from within the TRNSYS input file. Files
                that are assigned to a logical unit number using a DESIGNATE
                statement will not be opened by the TRNSYS kernel.
            file_counter (Iterator[int], optional): Counter for logical unit
                assignment. Defaults to the context's file counter.
        """
        self.designate = designate
        self.parameter = parameter
        self.answers = [Path(answer) for answer in answers]
        self.default = Path(default)
        self.question = question

        if file_counter is None:
            from trnsystor.context import _default_context

            file_counter = _default_context.free_logical_units()
        # The model and the key of the parameter holding the logical unit, if linked
        self._model: Any = None
        self._key: str | None = None
        self._logical_unit = next(file_counter)

        self.value = self.default

    @property
    def logical_unit(self):
        """The logical unit of the file, as written on the ASSIGN statement.

        Once linked to its designated parameter, the value of that parameter *is*
        the logical unit: setting one sets the other. A value below 1 (typically
        -1) means that the file is not used.

        Raises:
            ValueError: If the parameter is set to an Equation or a Constant that
                is not simply an integer.
        """
        logical_unit = self._evaluate_logical_unit()
        if logical_unit is None:
            raise ValueError(
                f"Parameter '{self.parameter}' holds the logical unit of an external "
                f"file but its value, '{self._parameter_value}', can't be evaluated "
                "to an integer, which the ASSIGN statement requires"
            )
        return logical_unit

    @logical_unit.setter
    def logical_unit(self, value):
        try:
            value = operator.index(value)
        except TypeError:
            raise TypeError(
                f"The logical unit must be an integer, not {type(value).__name__}. "
                "To use an Equation, set it as the value of the designated parameter"
            ) from None
        if self._key is None:
            self._logical_unit = value
        else:
            # Not checked against the bounds of the proforma: some proformas cap
            # the logical unit at 999 and exclude the -1 used for "no file".
            self._parameter.value = Quantity(value, "dimensionless")

    @property
    def _parameter(self) -> Any:
        """The designated parameter, which can be replaced at any time."""
        return self._model.parameters[self._key]

    @property
    def _parameter_value(self):
        return getattr(self._parameter, "value", self._parameter)

    @property
    def _has_default_unit(self):
        """True if the designated parameter has the default of the proforma."""
        return (
            self._key is not None and self._parameter_value == self._parameter.default
        )

    @property
    def _is_symbolic(self):
        """True if the logical unit is held by an Equation or a Constant."""
        return self._key is not None and not isinstance(self._parameter_value, Quantity)

    def _evaluate_logical_unit(self):
        """Return the logical unit, or None if it can't be evaluated."""
        if self._key is None:
            return self._logical_unit
        value = self._parameter_value
        if isinstance(value, Quantity):
            number = value.m
        else:
            number = getattr(value, "equals_to", None)
        # Leave out the outputs of other models, which vary during the simulation.
        if not isinstance(number, numbers.Real | str):
            return None
        try:
            number = float(number)
        except ValueError:
            return None
        return int(number) if number.is_integer() else None

    def _logical_unit_in_use(self):
        """Return the logical unit, or None if it is unknown."""
        try:
            return self._evaluate_logical_unit()
        except AssertionError:
            # The cycles of the model can't be resolved. That must not prevent from
            # creating other models.
            return None

    def _link(self, model, key):
        """Store the logical unit in the parameter `key` of `model`."""
        logical_unit = self.logical_unit
        self._model, self._key = model, key
        self.logical_unit = logical_unit

    @classmethod
    def from_tag(cls, tag, file_counter=None):
        """Create ExternalFile from Tag.

        Args:
            tag (Tag): The XML tag with its attributes and contents.
            file_counter (Iterator[int], optional): Counter for logical unit
                assignment.
        """
        question = tag.find("question").text
        default = tag.find("answer").text
        answers = [
            tag.text for tag in tag.find("answers").children if isinstance(tag, Tag)
        ]
        parameter_tag = tag.find("parameter")
        parameter = parameter_tag.text.strip() if parameter_tag else None
        designate = tag.find("designate").text
        return cls(
            question, default, answers, parameter, designate, file_counter=file_counter
        )
