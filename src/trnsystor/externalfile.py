"""ExternalFile module."""

from __future__ import annotations

from pathlib import Path

from bs4 import Tag

from trnsystor.quantity import Quantity
from trnsystor.statement import Constant, Equation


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

            file_counter = _default_context.file_counter
        self._variable = None  # the Parameter holding the logical unit, if linked
        self._logical_unit = next(file_counter)

        self.value = self.default

    @property
    def logical_unit(self):
        """The logical unit of the file, as written on the ASSIGN statement.

        Once linked to its designated parameter, the value of that parameter *is*
        the logical unit: setting one sets the other. It is a str (the name) if the
        parameter is set to an Equation or a Constant.
        """
        if self._variable is None:
            return self._logical_unit
        value = self._variable.value
        return value.name if isinstance(value, Equation | Constant) else int(value.m)

    @logical_unit.setter
    def logical_unit(self, value):
        if self._variable is None:
            self._logical_unit = value
        else:
            # Not checked against the bounds of the proforma: some proformas cap
            # the logical unit at 999 and exclude the -1 used for "no file".
            self._variable.value = Quantity(value, "dimensionless")

    def _link(self, variable):
        """Store the logical unit in `variable`, the designated parameter."""
        logical_unit = self.logical_unit
        self._variable = variable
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
