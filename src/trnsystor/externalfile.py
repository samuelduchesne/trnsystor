"""ExternalFile module."""

from __future__ import annotations

import copy
import itertools
import logging
import math
from pathlib import Path

from bs4 import Tag

from trnsystor.statement import Constant, Equation
from trnsystor.typevariable import TypeVariable
from trnsystor.utils import _parse_value, standardize_name

_FIRST_UNIT = 30  # as the file counter of DeckContext
_SYMBOLS = (Constant, Equation)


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
        # (model, key of the parameter or None) once the file belongs to a model
        self._binding = None
        # (symbol, unit) of a loaded deck, for a symbol that can't be evaluated
        self._deck_unit = None

        self.value = self.default

    def _bind_parameter(self, model, used, bound, from_proforma=False):
        """Allocate an available unit, within the parameter bounds if possible.

        Args:
            model (TrnsysModel): The model this file belongs to.
            used (set of int): Units that can't be allocated. Updated in place.
            bound (set of str): Keys of the parameters that already designate
                another file. Updated in place.
            from_proforma (bool): The parameter has its default value. If it is
                not a valid unit, the file is optional and stays disabled.
        """
        self._binding = (model, None)
        key = standardize_name(self.parameter)
        lower, upper = 1, math.inf
        if key in bound:
            logging.getLogger(__name__).warning(
                "Multiple external files refer to %s. Giving %s a separate unit.",
                self.parameter,
                self.question,
            )
        elif key in model.parameters:
            bound.add(key)
            self._binding = (model, key)
            if self._is_symbolic:
                used.add(self._resolved_unit())
                return  # Preserve an explicit symbolic assignment on copy.
            if from_proforma and self._is_disabled:
                return
            param = model.parameters[key]
            lower = math.ceil(max(1, float(param.min)))
            upper = float(param.max)

        unit = self._logical_unit
        if unit in used or not lower <= unit <= upper:
            # Fortran runtimes use low units, such as 5 and 6 for the console
            lower = max(_FIRST_UNIT, lower)
            for first in (max(lower, unit), lower):
                unit = next(n for n in itertools.count(first) if n not in used)
                if unit <= upper:
                    break
        # When every unit within the bounds is used, this is the next one above.
        self._store_unit(unit)
        used.add(unit)

    def _store_unit(self, unit):
        """Set the unit and its parameter, regardless of the parameter bounds."""
        self._logical_unit = unit
        model, key = self._binding or (None, None)
        if model is not None and key is not None:
            param = model.parameters[key]
            param.value = _parse_value(unit, param.type, param.unit)

    def _detached_copy(self):
        """Return a copy that belongs to no model and prefers the same unit."""
        new = copy.copy(self)
        new._logical_unit = self._reserved_unit()
        new._binding = None
        return new

    @property
    def _is_disabled(self):
        """TRNSYS uses a logical unit of -1 for "no file"."""
        return self._reserved_unit() <= 0

    @property
    def _is_symbolic(self):
        return isinstance(self._unit_value, _SYMBOLS)

    @property
    def _unit_value(self):
        model, key = self._binding or (None, None)
        if model is None or key is None:
            return self._logical_unit
        param = model.parameters.data[key]
        return param if isinstance(param, Equation) else param.value

    def _resolved_unit(self):
        value = self._unit_value
        if not isinstance(value, _SYMBOLS):
            return self._to_unit(value)
        unit = self._to_unit(value.equals_to)
        name, deck_unit = self._deck_unit or (None, None)
        return deck_unit if unit is None and name == value.name else unit

    @staticmethod
    def _to_unit(value):
        if value is None or isinstance(value, TypeVariable):
            return None  # A variable changes during the simulation.
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return int(number) if number.is_integer() else None

    def _reserved_unit(self):
        """Return the unit, or the last known one if it can't be resolved."""
        try:
            unit = self._resolved_unit()
        except (KeyError, ValueError):  # the parameters of the model are invalid
            unit = None
        return self._logical_unit if unit is None else unit

    @property
    def logical_unit(self):
        """ASSIGN requires an integer even when its parameter is symbolic."""
        unit = self._resolved_unit()
        if unit is None:
            raise ValueError(
                f"Cannot resolve logical unit for {self.parameter}: "
                "its value must be a constant integer"
            )
        return unit

    @logical_unit.setter
    def logical_unit(self, value):
        model, key = self._binding or (None, None)
        if model is not None and key is not None:
            if self._is_symbolic:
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
