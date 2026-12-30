"""Serializers for TypeVariable collections."""

from __future__ import annotations

from typing import TYPE_CHECKING

import tabulate as _tabulate

if TYPE_CHECKING:
    from trnsystor.collections.derivatives import DerivativesCollection
    from trnsystor.collections.externalfile import ExternalFileCollection
    from trnsystor.collections.initialinputvalues import InitialInputValuesCollection
    from trnsystor.collections.input import InputCollection
    from trnsystor.collections.parameter import ParameterCollection
    from trnsystor.collections.specialcards import SpecialCardsCollection

# Types whose excess inputs are left out of the deck. The shape of a proforma is
# not enough to tell: a plain parameter of any other type may hold the number of
# inputs or the position of one. Before adding a type number here, check that none
# of its parameters does, in any mode of the type.
_TRIMMABLE_PRINTER_TYPES = frozenset({25})


def serialize_parameters(obj: ParameterCollection) -> str:
    """Return deck representation of ParameterCollection."""
    from trnsystor.quantity import Quantity
    from trnsystor.statement import Constant, Equation

    head = f"PARAMETERS {obj.size}\n"
    v_ = []
    for index, (key, param) in enumerate(obj.items(), start=1):
        if isinstance(param, Equation):
            # A replacement Equation occupies the parameter's slot directly.
            v_.append((param.name, f"! {index} {key}"))
        elif not param._is_question:
            if isinstance(param.value, Constant | Equation):
                v_.append(
                    (
                        param.value.name,
                        f"! {param.one_based_idx} {param.name}",
                    )
                )
            elif isinstance(param.value, Quantity):
                v_.append(
                    (
                        param.value.m,
                        f"! {param.one_based_idx} {param.name}",
                    )
                )
            else:
                model_name = (
                    param.model.name if param.model is not None else "<unknown>"
                )
                raise NotImplementedError(
                    f"Printing parameter '{param.name}' of type "
                    f"'{type(param.value)}' from unit "
                    f"'{model_name}' is not supported"
                )
    params_str = _tabulate.tabulate(v_, tablefmt="plain", numalign="left")
    return head + params_str + "\n"


def _without_excess_inputs(
    obj: InputCollection | InitialInputValuesCollection, min_inputs: int = 0
) -> list:
    """Return the inputs to print, without the excess ones of printers.

    Trailing inputs are dropped as long as they belong to the cycle, are
    unconnected and still have their proforma default as initial value (TRNSYS
    holds an unconnected input at its initial value). The minimum size of the
    cycle is always kept, and so are the first `min_inputs` inputs. Unconnected
    inputs before a kept one stay, so that positions do not change.

    This only applies to the types in `_TRIMMABLE_PRINTER_TYPES`, and only if
    their proforma confirms that nothing else depends on the number of inputs or
    on their positions: the input cycle is sized by a question, is the only cycle,
    and the type has no outputs and no special cards. Type46, for example, is left
    as is because its parameters and its LABELS card refer to inputs.

    Args:
        obj: The inputs or initial input values of a model.
        min_inputs: Number of leading inputs to keep in any case, because the
            deck refers to them elsewhere.
    """
    inputs = list(obj.values())
    model = inputs[0]._require_model()
    cycles = model._meta.cycles
    if (
        len(cycles) != 1
        or not cycles[0].is_question
        or len(cycles[0].idxs) != 1
        or model.outputs.size > 0
        or model.special_cards.size > 0
        or model.type_number not in _TRIMMABLE_PRINTER_TYPES
    ):
        return inputs

    n_fixed = sum(not v._iscycle for v in inputs)
    min_size = max(n_fixed + cycles[0].cycles[0].default, min_inputs, 1)
    while (
        len(inputs) > min_size
        and inputs[-1]._iscycle
        and not inputs[-1].is_connected
        and inputs[-1].value == inputs[-1].default
    ):
        inputs.pop()
    return inputs


def serialize_inputs(obj: InputCollection, min_inputs: int = 0) -> str:
    """Return deck representation of InputCollection."""
    from trnsystor.statement import Constant, Equation
    from trnsystor.typevariable import TypeVariable

    if obj.size == 0:
        return ""

    inputs = _without_excess_inputs(obj, min_inputs)
    head = f"INPUTS {len(inputs)}\n"
    _ins = []
    for input in inputs:
        if input.is_connected:
            if isinstance(input.predecessor, Equation | Constant):
                _ins.append(
                    (
                        input.predecessor.name,
                        _input_help_text(input),
                    )
                )
            elif isinstance(input.predecessor, TypeVariable):
                pred_model = input.predecessor._require_model()
                _ins.append(
                    (
                        f"{pred_model.unit_number},{input.predecessor.one_based_idx}",
                        _input_help_text(input),
                    )
                )
            else:
                raise NotImplementedError(
                    f"With unit {input.model.name}, printing input "
                    f"'{input.name}' connected with output of "
                    f"type '{type(input.connected_to)}' from unit "
                    f"'{input.connected_to.model.name}' is not supported"
                )
        else:
            _ins.append(
                (
                    "0,0",
                    f"! [unconnected] {input.model.name}:{input.name}",
                )
            )
    core = _tabulate.tabulate(_ins, tablefmt="plain", numalign="left")
    return str(head) + core + "\n"


def _input_help_text(input_type) -> str:
    """Generate help text for input connection."""
    return (
        f"! {input_type.predecessor.model.name}:"
        f"{input_type.predecessor.name} -> "
        f"{input_type.model.name}:{input_type.name}"
    )


def serialize_initial_input_values(
    obj: InitialInputValuesCollection, min_inputs: int = 0
) -> str:
    """Return deck representation of InitialInputValuesCollection."""
    from trnsystor.quantity import Quantity

    if obj.size == 0:
        return ""

    head = "*** INITIAL INPUT VALUES\n"
    input_tuples = [
        (
            v.value.m if isinstance(v.value, Quantity) else v.value,
            f"! {v.name}",
        )
        for v in _without_excess_inputs(obj, min_inputs)
    ]
    core = _tabulate.tabulate(input_tuples, tablefmt="plain", numalign="left")
    return head + core + "\n"


def serialize_derivatives(obj: DerivativesCollection) -> str:
    """Return deck representation of DerivativesCollection."""
    if obj.size == 0:
        return ""

    head = f"DERIVATIVES {obj.size}\n"
    _ins = [(derivative.value.m, f"! {derivative.name}") for derivative in obj.values()]
    core = _tabulate.tabulate(_ins, tablefmt="plain", numalign="left")
    return head + core + "\n"


def serialize_external_files(obj: ExternalFileCollection) -> str:
    """Return deck representation of ExternalFileCollection."""
    # A file whose logical unit is -1 is disabled
    v_ = [
        ("ASSIGN", f'"{ext_file.value}"', ext_file.logical_unit)
        for ext_file in obj.values()
        if ext_file.logical_unit > 0
    ]
    if v_:
        head = "*** External files\n"
        core = _tabulate.tabulate(v_, tablefmt="plain", numalign="left")
        return str(head) + str(core)
    else:
        return ""


def serialize_special_cards(obj: SpecialCardsCollection) -> str:
    """Return deck representation of SpecialCardsCollection."""
    if obj.size == 0:
        return ""

    _ins = [[" ".join(a for a in [sc.name, sc.default] if a)] for sc in obj]
    core = _tabulate.tabulate(_ins, tablefmt="plain")
    return core
