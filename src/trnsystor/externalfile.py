"""ExternalFile module."""

from __future__ import annotations

import logging
import math
from pathlib import Path

from bs4 import Tag

from trnsystor.statement import Constant, Equation
from trnsystor.utils import _parse_value, standardize_name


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
            parameter (str): The parameter associated with the external file.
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
        self._logical_unit = next(file_counter)
        self._binding = None

        self.value = self.default

    def _bind_parameter(self, model, used, bound):
        """Allocate an available unit within the proforma's parameter bounds."""
        self._binding = None
        key = standardize_name(self.parameter)
        lower, upper = 30, math.inf
        if key in bound:
            logging.getLogger(__name__).warning(
                "Multiple external files refer to %s. Giving %s a separate unit.",
                self.parameter,
                self.question,
            )
        elif key in model.parameters:
            bound.add(key)
            self._binding = (model, key)
            if isinstance(self._unit_value, Constant | Equation):
                return  # Preserve an explicit symbolic assignment on copy.
            param = model.parameters[key]
            lower = math.ceil(max(1, float(param.min)))
            upper = float(param.max)

        unit = max(lower, self._logical_unit)
        while unit <= upper and unit in used:
            unit += 1
        if unit > upper:
            unit = lower
            while unit <= upper and unit in used:
                unit += 1
        if unit > upper:
            raise ValueError(f"No free logical unit for {self.parameter}")
        self.logical_unit = unit
        used.add(unit)

    @property
    def _unit_value(self):
        if self._binding is None:
            return self._logical_unit
        model, key = self._binding
        param = model.parameters[key]
        return param if isinstance(param, Equation) else param.value

    def _resolved_unit(self):
        value = self._unit_value
        if isinstance(value, Constant | Equation):
            value = value.equals_to
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return int(number) if number.is_integer() else None

    @property
    def logical_unit(self):
        """ASSIGN requires an integer even when its parameter is symbolic."""
        unit = self._resolved_unit()
        if unit is None:
            raise ValueError(f"Cannot resolve logical unit for {self.parameter}")
        return unit

    @logical_unit.setter
    def logical_unit(self, value):
        if self._binding is not None:
            model, key = self._binding
            if isinstance(self._unit_value, Constant | Equation):
                raise ValueError(f"Cannot renumber symbolic logical unit {key}")
            param = model.parameters[key]
            # This value does not control a cycle. Invalidating all collections
            # here would discard user replacements in the copied model.
            param.value = _parse_value(
                value, param.type, param.unit, (param.min, param.max)
            )
        self._logical_unit = value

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
        parameter = tag.find("parameter").text
        designate = tag.find("designate").text
        return cls(
            question, default, answers, parameter, designate, file_counter=file_counter
        )
