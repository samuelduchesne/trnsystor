"""Consistency of the logical units of external files (issue #26)."""

import logging
import re
from pathlib import Path

import pytest

from trnsystor.context import DeckContext
from trnsystor.deck import Deck
from trnsystor.statement import Equation
from trnsystor.trnsysmodel import MetaData, TrnsysModel

INPUT_FILES = Path("tests/input_files")
LOGICAL_UNIT = "Logical_unit"

# A Type15-3 with two external files: `parameter` links the second.
SECOND_FILE = """<externalFile>
<question>Second file?</question><answer>second.txt</answer>
<answers><answer>second.txt</answer></answers>
{parameter}<designate>no</designate>
</externalFile></externalFiles>"""


@pytest.fixture
def ctx():
    return DeckContext()


def load(name, ctx):
    return TrnsysModel.from_xml(INPUT_FILES / f"{name}.xml", ctx=ctx)


def assigned_units(model):
    """Return the logical units written on the ASSIGN lines of the model."""
    return re.findall(r'^ASSIGN\s+".*"\s+(\S+)$', model._to_deck(), re.M)


def written_parameter(model, name):
    """Return the value written in the PARAMETERS block for parameter `name`."""
    pattern = rf"^(\S+)\s+! \d+ {re.escape(name)}$"
    return re.search(pattern, model._to_deck(), re.M).group(1)


def two_file_model(tmp_path, ctx, parameter):
    xml = (INPUT_FILES / "Type15-3.xml").read_text()
    assert "</externalFiles>" in xml
    path = tmp_path / "Type15-3.xml"
    path.write_text(
        xml.replace("</externalFiles>", SECOND_FILE.format(parameter=parameter))
    )
    return TrnsysModel.from_xml(path, ctx=ctx)


def test_parameter_matches_assign_for_every_model(ctx):
    names = [
        "Type15-3",
        "Type15-3",
        "Type9c",
        "Type25c",
        "Type107-simplified",
        "Type46a",
        "Type65c",
    ]
    models = [load(name, ctx) for name in names]

    units = []
    for model in models:
        (file,) = model.external_files.values()
        (unit,) = assigned_units(model)
        assert written_parameter(model, file.parameter) == unit
        units.append(unit)
    assert units == [str(30 + i) for i in range(len(names))]


def test_two_files_with_distinct_parameters(tmp_path, ctx):
    load("Type15-3", ctx)
    tag = "<parameter>Tilted Surface Radiation Mode</parameter>"
    model = two_file_model(tmp_path, ctx, tag)

    assert assigned_units(model) == ["31", "32"]
    assert written_parameter(model, "Logical unit") == "31"
    assert written_parameter(model, "Tilted Surface Radiation Mode") == "32"


@pytest.mark.parametrize("tag", ["", "<parameter/>", "<parameter>Nope</parameter>"])
def test_file_without_designated_parameter(tmp_path, ctx, tag):
    model = two_file_model(tmp_path, ctx, tag)

    assert assigned_units(model) == ["30", "31"]
    assert written_parameter(model, "Logical unit") == "30"


def test_model_without_external_files_is_unchanged(ctx):
    load("Type15-3", ctx)
    model = load("Type146", ctx)
    assert assigned_units(model) == []
    assert next(ctx.file_counter) == 31


def test_allocated_unit_ignores_proforma_bounds():
    """Type9c caps its logical unit at 999, which must not prevent loading."""
    model = load("Type9c", DeckContext(file_counter=iter([1000])))
    assert assigned_units(model) == ["1000"]
    assert written_parameter(model, "Logical unit for input file") == "1000"


def test_setting_parameter_updates_assign(ctx):
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT] = 45
    assert model.external_files[0].logical_unit == 45
    assert assigned_units(model) == ["45"]


def test_setting_logical_unit_updates_parameter(ctx):
    model = load("Type15-3", ctx)
    model.external_files[0].logical_unit = 45
    assert written_parameter(model, "Logical unit") == "45"
    assert assigned_units(model) == ["45"]


def test_parameter_set_to_equation(ctx):
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT].value = Equation.from_expression("lu = 45")
    assert written_parameter(model, "Logical unit") == "lu"
    assert assigned_units(model) == ["lu"]


def test_link_survives_cache_invalidation(ctx):
    load("Type15-3", ctx)
    model = load("Type15-3", ctx)
    model.parameters["Number_of_surfaces"] = 2
    assert written_parameter(model, "Logical unit") == "31"
    assert assigned_units(model) == ["31"]


def test_copy_gets_its_own_logical_unit(ctx):
    model = load("Type15-3", ctx)
    new = model.copy()

    for each, unit in ((model, "30"), (new, "31")):
        assert written_parameter(each, "Logical unit") == unit
        assert assigned_units(each) == [unit]

    new.external_files[0].logical_unit = 50
    assert assigned_units(new) == ["50"]
    assert assigned_units(model) == ["30"]


def test_update_meta_links_new_files(ctx):
    model = load("Type15-3", ctx)
    model.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    model._invalidate_cache()
    assert assigned_units(model) == ["31"]
    assert written_parameter(model, "Logical unit") == "31"


def deck_block(unit, logical_unit, assign=True):
    lines = [
        f"UNIT {unit} TYPE 15 Weather",
        "*$UNIT_NAME Weather",
        r"*$MODEL .\Type15-3.xml",
        "*$POSITION 100 100",
        "*$LAYER Main",
        "PARAMETERS 9",
        *("3", str(logical_unit), "5", "0.2", "0.7", "1", "1", "0", "0"),
    ]
    if assign:
        lines += ["*** External files", f'ASSIGN "w{unit}.tm2" {logical_unit}']
    return "\n".join(lines)


def loads(*blocks):
    header = "VERSION 18\nSIMULATION 0 8760 1\n"
    text = header + "\n\n".join(blocks) + "\nEND\n"
    return Deck.loads(text, proforma_root=INPUT_FILES)


def test_loaded_deck_keeps_its_logical_units():
    # In the reverse of the allocation order, so that a coincidence can't pass.
    deck = loads(deck_block(1, 41), deck_block(2, 30))
    again = Deck.loads(str(deck), proforma_root=INPUT_FILES)

    for each in (deck, again):
        assert [assigned_units(m) for m in each.models] == [["41"], ["30"]]
        assert [written_parameter(m, "Logical unit") for m in each.models] == [
            "41",
            "30",
        ]


def test_models_added_to_loaded_deck_avoid_its_logical_units():
    deck = loads(deck_block(1, 32), deck_block(2, 33))
    used = {"32", "33"}
    for _ in range(4):
        (unit,) = assigned_units(load("Type15-3", deck._ctx))
        assert unit not in used
        used.add(unit)


def test_no_assign_for_disabled_file():
    """TRNSYS uses -1 for "no file": there is no unit to assign a file to."""
    deck = loads(
        deck_block(1, 41),
        "UNIT 2 TYPE 25 Printer\n*$UNIT_NAME Printer\n*$MODEL .\\Type25c.xml\n"
        "*$POSITION 100 100\n*$LAYER Main\n",
    )
    printer = deck.models.iloc[2]
    printer.external_files[0].logical_unit = -1
    assert written_parameter(printer, "Logical unit") == "-1"
    assert "ASSIGN" not in printer._to_deck()
    assert assigned_units(printer.copy()) == []


def test_integrity_check_warns_on_shared_logical_unit(ctx, caplog):
    models = [load("Type15-3", ctx), load("Type9c", ctx)]
    deck = Deck("test", models=models, ctx=ctx)

    with caplog.at_level(logging.WARNING):
        deck.check_deck_integrity()
    assert "logical unit" not in caplog.text

    models[0].parameters[LOGICAL_UNIT] = 31
    with caplog.at_level(logging.WARNING):
        deck.check_deck_integrity()
    assert "logical unit(s) 31" in caplog.text
