"""Resolver: builds domain objects from a ParsedDeck.

Takes the intermediate representation produced by
:func:`~trnsystor.parsing.parser.parse` and constructs the actual
:class:`~trnsystor.deck.Deck` with fully-resolved connections.

The resolver performs two sweeps over the parsed data:

1. **Build** — create all components (TrnsysModel, EquationCollection,
   ConstantCollection) and control cards from the IR.
2. **Connect** — resolve input connections now that all components exist.

This replaces the old two-full-pass parsing strategy with one parse
(already done) plus one in-memory sweep for connections.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from shapely.geometry import LineString

from trnsystor.anchorpoint import AnchorPoint
from trnsystor.collections.constant import ConstantCollection
from trnsystor.collections.equation import EquationCollection
from trnsystor.context import DeckContext
from trnsystor.controlcards import ControlCards
from trnsystor.linkstyle import _studio_to_linestyle
from trnsystor.name import Name
from trnsystor.statement import (
    DFQ,
    Constant,
    End,
    EqSolver,
    Equation,
    Limits,
    List,
    NaNCheck,
    OverwriteCheck,
    Simulation,
    Solver,
    TimeReport,
    Tolerances,
    Version,
    Width,
)
from trnsystor.trnsysmodel import TrnsysModel
from trnsystor.utils import find_closest, get_rgb_from_int, resolve_type

if TYPE_CHECKING:
    from trnsystor.collections.externalfile import ExternalFileCollection
    from trnsystor.component import Component
    from trnsystor.deck import Deck
    from trnsystor.externalfile import ExternalFile
    from trnsystor.parsing.tokens import (
        ParsedDeck,
        ParsedEquationsBlock,
        ParsedExternalFile,
        ParsedLink,
        ParsedStudioMarkup,
        ParsedUnitBlock,
        ParsedUserConstantsBlock,
    )

log = logging.getLogger(__name__)

# CONNECTION_SET format regex
_CONNECTION_SET_RE = re.compile(
    r"(?P<u1>\d+):(?P<u2>\d+):"
    r"(?P<v1>\d+):(?P<v2>\d+):"
    r"(?P<order>[^:]*):(?P<color>[^:]*):(?P<linestyle>[^:]*):"
    r"(?P<linewidth>[^:]*):(?P<ignored>[^:]*):(?P<path>.*)"
)


def resolve(
    parsed: ParsedDeck,
    proforma_root: Path | str | None = None,
    ctx: DeckContext | None = None,
    name: str = "unnamed",
    **deck_kwargs,
) -> Deck:
    """Build a :class:`Deck` from a :class:`ParsedDeck`.

    Args:
        parsed: The parsed intermediate representation.
        proforma_root: Directory containing XML proformas.
        ctx: Scoped context. A fresh one is created if None.
        name: Deck name.
        **deck_kwargs: Extra keyword arguments for the Deck constructor.

    Returns:
        A fully-resolved :class:`Deck` with components and connections.
    """
    from trnsystor.deck import Deck

    if ctx is None:
        ctx = DeckContext(unit_counter=itertools.count(100_000))
    proforma_root = Path.cwd() if proforma_root is None else Path(proforma_root)

    # A deck holds one model per unit number: the last one
    units = {ub.unit.unit_number: ub for ub in parsed.units}
    if len(units) < len(parsed.units):
        log.warning("Some UNIT numbers are duplicated. Only the last one is kept.")
        parsed = replace(
            parsed,
            units=[u for u in parsed.units if u is units[u.unit.unit_number]],
        )

    # Phase 1: Build control cards
    cc = _build_control_cards(parsed, ctx)

    # Phase 2: Build all components
    dck = Deck(control_cards=cc, name=name, ctx=ctx, **deck_kwargs)
    _build_components(parsed, dck, proforma_root, ctx)

    # Phase 3: Resolve connections (inputs referencing other units)
    _resolve_connections(parsed, dck)

    # Phase 4: Apply link styles
    _apply_link_styles(parsed, dck)

    return dck


def _build_control_cards(parsed: ParsedDeck, ctx: DeckContext) -> ControlCards:
    """Build ControlCards from the parsed IR."""
    cc = ControlCards()

    if parsed.version:
        cc.set_statement(Version.from_string(parsed.version.version))

    # Constants blocks → ConstantCollection on the control cards
    for block in parsed.constants_blocks:
        cb = ConstantCollection(ctx=ctx)
        for pc in block.constants:
            cb.update(Constant.from_expression(f"{pc.name}={pc.expression}", ctx=ctx))
        cc.set_statement(cb)

    if parsed.simulation:
        s = parsed.simulation

        # start/stop/step may be constant names or literal numbers
        def _parse_sim_val(val: str) -> int | Constant:
            try:
                return int(val)
            except ValueError:
                return Constant(val, ctx=ctx)

        start, stop, step = (_parse_sim_val(v) for v in (s.start, s.stop, s.step))
        cc.set_statement(Simulation(start, stop, step))  # type: ignore[arg-type]

    if parsed.tolerances:
        cc.set_statement(
            Tolerances(parsed.tolerances.integration, parsed.tolerances.convergence)
        )

    if parsed.limits:
        lim = parsed.limits
        cc.set_statement(Limits(lim.max_iterations, lim.max_warnings, lim.trace_limit))

    # Generic statements (DFQ, WIDTH, SOLVER, etc.)
    from trnsystor.statement import Map, NoCheck, NoList

    _STATEMENT_MAP = {
        "dfq": DFQ,
        "width": Width,
        "list": List,
        "nolist": NoList,
        "map": Map,
        "nocheck": NoCheck,
        "solver": Solver,
        "nan_check": NaNCheck,
        "overwrite_check": OverwriteCheck,
        "time_report": TimeReport,
        "eqsolver": EqSolver,
    }
    for stmt in parsed.statements:
        cls = _STATEMENT_MAP.get(stmt.keyword)
        if cls:
            cc.set_statement(cls(*stmt.args))

    cc.set_statement(End())
    return cc


def _build_components(
    parsed: ParsedDeck,
    dck: Deck,
    proforma_root: Path,
    ctx: DeckContext,
) -> None:
    """Create all TrnsysModel, EquationCollection, ConstantCollection components."""

    # Build TrnsysModel components from UNIT blocks
    blocks = [
        (ub, _build_unit(ub, dck, proforma_root, ctx).external_files)
        for ub in parsed.units
    ]

    # Build equation blocks (standalone, not in user constants)
    for eq_block in parsed.equation_blocks:
        _build_equation_block(eq_block, dck, ctx, studio=eq_block.studio)

    # Build user constants blocks (equation blocks with studio metadata)
    for uc_block in parsed.user_constants_blocks:
        _build_user_constants_block(uc_block, dck, ctx)

    _load_logical_units(blocks, parsed.external_files, dck, ctx)


def _load_logical_units(
    blocks: list[tuple[ParsedUnitBlock, ExternalFileCollection]],
    other_files: list[ParsedExternalFile],
    dck: Deck,
    ctx: DeckContext,
) -> None:
    """Set the logical units of the external files from the deck.

    The parameters are trusted, whatever the ASSIGN lines say, unless files share
    a unit: see :func:`_repair_shared_units`.
    """
    symbols: dict[str, Constant | Equation] = {
        name.lower(): constant for name, constant in ctx.constants.items()
    }
    for component in dck.models:
        if isinstance(component, EquationCollection):
            symbols.update({name.lower(): eq for name, eq in component.items()})

    loaded: list[ExternalFile] = []
    not_in_deck: list[tuple[TrnsysModel, ExternalFile]] = []
    for ub, files in blocks:
        if _is_misaligned(ub, files):
            enabled = [file for file in files.values() if not file._is_disabled]
            if len(ub.external_files) == len(enabled):
                for file, statement in zip(enabled, ub.external_files, strict=True):
                    file._store_unit(statement.logical_unit)
                loaded += enabled
            else:
                not_in_deck += [(f._binding[0], f) for f in enabled if f._binding]
            continue
        for file in files.values():
            assert file._binding is not None
            model, key = file._binding
            values = ub.parameters.values if ub.parameters else ()
            value = dict(zip(model.parameters, values, strict=False)).get(key)
            if value is None:
                if not file._is_disabled:
                    not_in_deck.append((model, file))
                continue
            loaded.append(file)
            try:
                number = float(value)
            except ValueError:
                symbol = symbols.get(value.lower(), Equation(value))
                model.parameters[key].value = symbol
            else:
                if number.is_integer():
                    file._store_unit(int(number))

    _repair_shared_units(blocks, loaded)

    for ub, files in blocks:
        _set_unknown_units(ub, files)

    # Models added later must not get a unit of the deck, including those of the
    # ASSIGN lines that belong to no known file.
    known = {file._resolved_unit() or 0 for file in loaded}
    units = {a.logical_unit for ub, _ in blocks for a in ub.external_files}
    units.update(a.logical_unit for a in other_files)
    ctx.reserved_units |= units - known
    if units | known:
        first = max(next(ctx.file_counter), max(units | known) + 1)
        ctx.file_counter = itertools.count(first)
    for model, file in not_in_deck:
        model._bind_external_files([file])

    # Models that were already in the context, which can end up in the same deck
    deck_models = {id(component) for component in dck.models}
    others = {
        file._reserved_unit(): model
        for model in ctx.graph
        if isinstance(model, TrnsysModel) and id(model) not in deck_models
        for file in model.external_files.values()
    }
    for ub, files in blocks:
        for unit in (file._reserved_unit() for file in files.values()):
            if unit > 0 and unit in others:
                log.warning(
                    "[%d]Type%d of the loaded deck uses the logical unit %d of "
                    "another model of the context: %s",
                    ub.unit.unit_number,
                    ub.unit.type_number,
                    unit,
                    others[unit],
                )


def _is_misaligned(ub: ParsedUnitBlock, files: ExternalFileCollection) -> bool:
    """Whether the parameters of the deck can't be paired with those of the model.

    This occurs when the size of a cycle was not accepted. The logical units were
    then read from the wrong lines, so they are reset to their default.
    """
    if not files or not ub.parameters:
        return False
    model = next(iter(files.values()))._binding[0]
    count = len(ub.parameters.values)
    if count == model.parameters.size:
        return False
    log.warning(
        "Unit %d: the deck has %d parameters but the model has %d. Logical units are "
        "taken from the ASSIGN lines of the unit if there is one per external file, "
        "or else allocated. Check the parameters of this unit.",
        ub.unit.unit_number,
        count,
        model.parameters.size,
    )
    for _, key in (file._binding for file in files.values()):
        if key is not None:
            model.parameters[key].value = model.parameters[key].default
    return True


def _set_unknown_units(ub: ParsedUnitBlock, files: ExternalFileCollection) -> None:
    """Take the units of symbols that can't be evaluated from the ASSIGN lines."""
    units = [file._resolved_unit() for file in files.values()]
    unknown = [f for f, u in zip(files.values(), units, strict=True) if u is None]
    assigned = [a.logical_unit for a in ub.external_files]
    for unit in units:
        if unit in assigned:
            assigned.remove(unit)
    for file in unknown:
        if not file._is_symbolic:
            continue
        name = file._unit_value.name
        if not assigned:
            log.warning(
                "Unit %d: the logical unit '%s' can't be evaluated and has no "
                "ASSIGN line. None will be written.",
                ub.unit.unit_number,
                name,
            )
        # 0 is not a logical unit: no ASSIGN line is written
        file._deck_unit = (name, assigned.pop(0) if assigned else 0)


def _repair_shared_units(
    blocks: list[tuple[ParsedUnitBlock, ExternalFileCollection]],
    loaded: list[ExternalFile],
) -> None:
    """Use the ASSIGN lines of the units whose files share a logical unit.

    Such a deck is invalid. This is what trnsystor<=1.5.0 wrote: the default of
    the proforma in every parameter, and the actual units on the ASSIGN lines.
    Hence, only the parameters that have their default value are changed, or those
    whose unit was just given to another file by this function.
    """
    given: set[int] = set()

    def is_repairable(file: ExternalFile) -> bool:
        assert file._binding is not None
        model, key = file._binding
        if key is None:
            return True
        if file._is_symbolic:
            return False
        unit = file._resolved_unit()
        return unit in given or unit == resolve_type(model.parameters[key].default)

    while True:
        counts = Counter(file._resolved_unit() for file in loaded)
        shared = {u for u, n in counts.items() if u is not None and u > 0 and n > 1}
        if not shared:
            return
        changes = []
        for ub, files in blocks:
            units = {id(file): file._resolved_unit() for file in files.values()}
            enabled = [f for f in files.values() if not f._is_disabled]
            assigned = [a.logical_unit for a in ub.external_files]
            if len(assigned) != len(enabled) or not any(
                file in loaded and units[id(file)] in shared for file in enabled
            ):
                continue
            mismatched = []
            for file in enabled:
                if units[id(file)] in assigned:
                    assigned.remove(units[id(file)])
                else:
                    mismatched.append(file)
            if all(is_repairable(file) for file in mismatched):
                changes += [
                    (ub.unit.unit_number, *change)
                    for change in zip(mismatched, assigned, strict=True)
                ]
        if not changes:
            log.warning(
                "External files share the logical unit(s) %s. Check the deck.",
                ", ".join(map(str, sorted(shared))),
            )
            return
        for unit_number, file, unit in changes:
            log.warning(
                "Unit %d: the logical unit of '%s' is changed from %s, which is "
                "used by several files, to %d as on its ASSIGN line",
                unit_number,
                file.question,
                file._resolved_unit(),
                unit,
            )
            file._store_unit(unit)
            given.add(unit)


def _build_unit(
    ub: ParsedUnitBlock,
    dck: Deck,
    proforma_root: Path,
    ctx: DeckContext,
) -> TrnsysModel:
    """Build a single TrnsysModel from a ParsedUnitBlock."""
    unit_num = ub.unit.unit_number
    type_num = ub.unit.type_number
    name = ub.unit.name

    # Try to find proforma XML
    xml_path = None
    for studio_m in ub.studio:
        if studio_m.key == "model":
            tmf = Path(studio_m.value.strip().replace("\\", "/"))
            with contextlib.suppress(FileNotFoundError):
                xml_path = _find_proforma(tmf, proforma_root)
            break

    if xml_path is None:
        # Try globbing by type number
        xml_iter = proforma_root.glob(f"Type{type_num}*.xml")
        xml_path = next(iter(xml_iter), None)

    # Create the component
    if xml_path is not None:
        component = TrnsysModel.from_xml(xml_path, name=name, ctx=ctx)
    else:
        component = TrnsysModel(None, name=name, ctx=ctx)

    component._set_unit(unit_num)

    # Apply studio metadata
    _apply_studio(component, ub.studio)

    # Apply parameter values
    if ub.parameters and component._meta and component._meta.variables:
        values = ub.parameters.values
        component._answer_cycle_question("parameter", len(values))
        for i, val in enumerate(values):
            # setting a parameter can resize the collection
            if i >= component.parameters.size:
                break
            try:
                component.parameters[i] = float(val)
            except (KeyError, IndexError, ValueError) as exc:
                log.warning(
                    "Unit %d: parameter %d (%s) is not set: %s",
                    unit_num,
                    i + 1,
                    val,
                    exc,
                )
        _check_count(component, "parameters", len(values))

    # Size the inputs before connections are resolved
    if ub.inputs and component._meta and component._meta.variables:
        n_inputs = len(ub.inputs.connections)
        component._answer_cycle_question("input", n_inputs)
        _check_count(component, "inputs", n_inputs)

    dck.update_models(component)
    return component


def _check_count(component: TrnsysModel, key: str, count: int) -> None:
    """Warn when *component* doesn't have as many variables as in the deck."""
    size = getattr(component, key).size
    if size != count:
        log.warning(
            "Unit %d: the deck has %d %s but Type%s has %d",
            component.unit_number,
            count,
            key,
            component.type_number,
            size,
        )


def _build_equation_block(
    eq_block: ParsedEquationsBlock,
    dck: Deck,
    ctx: DeckContext,
    studio: tuple[ParsedStudioMarkup, ...] = (),
) -> Component:
    """Build an EquationCollection from a parsed equations block."""
    list_eq = [
        Equation.from_expression(f"{eq.name} = {eq.expression}")
        for eq in eq_block.equations
    ]
    component: Component = EquationCollection(
        list_eq, name=Name("block", registry=ctx.names), ctx=ctx
    )

    # Apply studio metadata (unit_number, position, etc.)
    _apply_studio(component, studio)

    dck.update_models(component)
    return component


def _build_user_constants_block(
    uc_block: ParsedUserConstantsBlock,
    dck: Deck,
    ctx: DeckContext,
) -> None:
    """Build components from a user constants block."""
    if uc_block.equations_block is not None:
        component = _build_equation_block(
            uc_block.equations_block, dck, ctx, studio=uc_block.studio
        )
        # Apply unit number from studio metadata
        for sm in uc_block.studio:
            if sm.key == "unit_number":
                try:
                    old = dck.models.iloc[int(sm.value.strip())]
                    dck.models.pop(old)
                except (KeyError, ValueError):
                    pass
                component._set_unit(int(sm.value.strip()))
                dck.update_models(component)


def _resolve_connections(parsed: ParsedDeck, dck: Deck) -> None:
    """Resolve input connections now that all components exist."""
    from trnsystor.deck import Deck as DeckClass

    for ub in parsed.units:
        if ub.inputs is None:
            continue

        try:
            component = dck.models.loc[ub.unit.unit_number]
        except KeyError:
            continue

        if component._meta is None or not component._meta.variables:
            continue

        # Inputs past n_inputs don't exist; index n_inputs could be a question
        n_inputs = component.inputs.size

        # Set input connections
        for i, conn in enumerate(ub.inputs.connections[:n_inputs]):
            raw = conn.raw
            try:
                DeckClass.set_typevariable(dck, i, component, raw, "inputs")
            except (KeyError, IndexError, ValueError) as exc:
                log.debug(
                    "Unit %d input %d (%s): %s",
                    ub.unit.unit_number,
                    i,
                    raw,
                    exc,
                )

        # Set initial input values
        for i, val in enumerate(ub.inputs.initial_values[:n_inputs]):
            try:
                DeckClass.set_typevariable(
                    dck, i, component, val, "initial_input_values"
                )
            except (KeyError, IndexError, ValueError) as exc:
                log.debug(
                    "Unit %d initial value %d (%s): %s",
                    ub.unit.unit_number,
                    i,
                    val,
                    exc,
                )


def _apply_link_styles(parsed: ParsedDeck, dck: Deck) -> None:
    """Apply link styles from parsed links."""
    for link in parsed.links:
        _apply_one_link(link, dck)


def _apply_one_link(link: ParsedLink, dck: Deck) -> None:
    """Apply a single link style."""
    m = _CONNECTION_SET_RE.match(link.connection_set)
    if not m:
        return

    try:
        u_model = dck.models.iloc[link.u]
        v_model = dck.models.iloc[link.v]
    except KeyError:
        return

    try:
        path_str = m.group("path").strip().split(":")
        mapping = AnchorPoint(u_model).studio_anchor_reverse_mapping

        u_coords = (int(m.group("u1")), int(m.group("u2")))
        v_coords = (int(m.group("v1")), int(m.group("v2")))
        loc = (
            mapping[find_closest(mapping.keys(), u_coords)],
            mapping[find_closest(mapping.keys(), v_coords)],
        )
        color = get_rgb_from_int(int(m.group("color")))
        linestyle = _studio_to_linestyle(int(m.group("linestyle")))
        linewidth = int(m.group("linewidth"))

        path = LineString([list(map(int, p.split(","))) for p in path_str])

        u_model.set_link_style(
            v_model,
            loc,
            tuple(c / 256 for c in color),
            linestyle,
            linewidth,
            path,
        )
    except (KeyError, ValueError):
        pass


def _find_proforma(tmf: Path, proforma_root: Path) -> Path:
    """Find a proforma XML file, trying multiple strategies."""
    # Try the exact path first
    if tmf.exists():
        return tmf

    # Try in proforma_root with same name
    xml_basename = tmf.stem + ".xml"
    candidate = proforma_root / xml_basename
    if candidate.exists():
        return candidate

    # Try globbing in proforma_root
    for xml in proforma_root.glob("*.xml"):
        if xml.name == xml_basename:
            return xml

    raise FileNotFoundError(f"Proforma not found: {tmf}")


def _apply_studio(
    component: Component,
    studio: tuple[ParsedStudioMarkup, ...],
) -> None:
    """Apply studio markup to a component."""
    for sm in studio:
        if sm.key == "unit_name":
            component.name = sm.value.strip()
        elif sm.key == "layer":
            component.set_component_layer(sm.value.strip())
        elif sm.key == "position":
            try:
                coords = list(map(float, sm.value.strip().split()))
                component.set_canvas_position(coords, False)
            except (ValueError, TypeError):
                pass
        elif sm.key == "model":
            # Model path is handled during unit construction
            pass
        elif sm.key == "unit_number":
            # Handled by caller for equation blocks
            pass
