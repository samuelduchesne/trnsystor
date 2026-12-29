"""Consistency of the logical units of external files (issue #26)."""

import logging
import re
from pathlib import Path

import pytest

from trnsystor.context import DeckContext
from trnsystor.deck import Deck
from trnsystor.externalfile import ExternalFile
from trnsystor.parsing.parser import parse
from trnsystor.quantity import Quantity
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


def test_two_files_designating_the_same_parameter(tmp_path, ctx, caplog):
    tag = "<parameter>Logical unit</parameter>"
    model = two_file_model(tmp_path, ctx, tag)

    assert assigned_units(model) == ["30", "31"]
    assert written_parameter(model, "Logical unit") == "30"
    assert "already holds the logical unit" in caplog.text


def test_designated_parameter_in_a_cycle(tmp_path, ctx, caplog):
    """The base of a cycle is not written: only its "-1", "-2"... copies are."""
    tag = "<parameter>Slope of surface</parameter>"
    model = two_file_model(tmp_path, ctx, tag)

    assert model.external_files[1]._key is None
    assert assigned_units(model) == ["30", "31"]
    assert "'Slope of surface'" in caplog.text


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


@pytest.mark.parametrize("value", ["lu", 45.5, Equation("lu", "45")])
def test_logical_unit_must_be_an_integer(ctx, value):
    model = load("Type15-3", ctx)
    with pytest.raises(TypeError, match="logical unit must be an integer"):
        model.external_files[0].logical_unit = value
    assert assigned_units(model) == ["30"]


def test_parameter_set_to_equation_assigns_its_value(ctx):
    """An ASSIGN statement needs a number, even if the parameter is a name."""
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT].value = Equation.from_expression("lu = 45")
    assert written_parameter(model, "Logical unit") == "lu"
    assert assigned_units(model) == ["45"]


@pytest.mark.parametrize("equals_to", ["other + 1", "45.5", None, "output"])
def test_parameter_set_to_unknown_equation(ctx, equals_to):
    model = load("Type15-3", ctx)
    if equals_to == "output":
        # Its current value is a number, but it varies during the simulation
        equals_to = load("Type146", ctx).outputs[0]
    model.parameters[LOGICAL_UNIT].value = Equation("lu", equals_to)
    Deck("test", models=[model], ctx=ctx).check_deck_integrity()
    model.copy()
    with pytest.raises(ValueError, match="'Logical unit'.*integer"):
        model._to_deck()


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


def test_copy_with_invalid_logical_unit(ctx):
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT].value = Quantity(45.5)
    assert model.copy().parameters[LOGICAL_UNIT].value.m == 45.5


def test_replacing_the_parameter_object(ctx):
    model = load("Type15-3", ctx)
    parameter = model.parameters[LOGICAL_UNIT].copy()
    parameter.value = Quantity(45)
    model.parameters[LOGICAL_UNIT] = parameter
    assert written_parameter(model, "Logical unit") == "45"
    assert assigned_units(model) == ["45"]


def test_update_meta_links_new_files(ctx):
    model = load("Type15-3", ctx)
    model.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    assert assigned_units(model) == ["30"]
    assert written_parameter(model, "Logical unit") == "30"

    model._invalidate_cache()  # the new variables are used from here on
    assert assigned_units(model) == ["31"]
    assert written_parameter(model, "Logical unit") == "31"


def test_update_meta_keeps_connections_and_values(ctx):
    weather, fan = load("Type15-3", ctx), load("Type146", ctx)
    weather.connect_to(fan, mapping={0: 0})
    weather.parameters["Ground_reflectance_no_snow"].value = Quantity(0.5)
    before = [weather._to_deck(), fan._to_deck()]
    assert "\n1,1 " in before[1]

    weather.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    fan.update_meta(MetaData.from_xml(INPUT_FILES / "Type146.xml"))

    assert [weather._to_deck(), fan._to_deck()] == before


def test_allocation_skips_units_in_use(ctx):
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT] = 31
    other = load("Type15-3", ctx)
    other.external_files[0].logical_unit = 33
    assert assigned_units(other.copy()) == ["34"]
    assert assigned_units(other) == ["33"]


def test_allocation_with_a_model_that_cannot_be_written(ctx, monkeypatch):
    """A broken model must not prevent from creating others."""
    model = load("Type15-3", ctx)

    def fail():
        raise AssertionError

    model._cache.clear()
    monkeypatch.setattr(model, "_get_parameters", fail)
    assert assigned_units(load("Type15-3", ctx)) == ["31"]


@pytest.mark.parametrize("key", [0, None])
def test_assigned_external_file_is_linked(ctx, key):
    model = load("Type15-3", ctx)
    question = next(iter(model.external_files))
    file = ExternalFile("Mine?", "a.txt", ["a.txt"], "Logical unit", "no")
    model.external_files[question if key is None else key] = file

    assert list(model.external_files) == [question]
    assert '"a.txt"' in model._to_deck()
    for each, unit in ((model, "30"), (model.copy(), "31")):
        assert assigned_units(each) == [unit]
        assert written_parameter(each, "Logical unit") == unit
    file.logical_unit = 50
    assert written_parameter(model, "Logical unit") == "50"


def test_external_file_of_another_model(ctx):
    first, second = load("Type15-3", ctx), load("Type15-3", ctx)
    second.external_files[0] = first.external_files[0]
    assert assigned_units(first) == ["30"]
    assert assigned_units(second) == ["31"]
    assert written_parameter(second, "Logical unit") == "31"


def test_added_external_file_is_linked(ctx):
    model = load("Type15-3", ctx)
    name = "Tilted Surface Radiation Mode"
    file = ExternalFile("New?", "a.txt", ["a.txt"], name, "no", iter([44]))
    model.external_files["New_"] = file
    assert assigned_units(model) == ["30", "44"]
    assert written_parameter(model, name) == "44"


def deck_block(unit, logical_unit, assign='ASSIGN "w.tm2" {}'):
    """Return a Type15-3 unit; `assign` is its ASSIGN line, if any."""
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
        lines += ["*** External files", assign.format(logical_unit)]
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


@pytest.mark.parametrize("assign", [None, "ASSIGN w1.tm2 {}"])
def test_added_models_avoid_units_without_quoted_assign(assign):
    deck = loads(deck_block(1, 32, assign), deck_block(2, 33, assign))
    units = [assigned_units(load("Type15-3", deck._ctx))[0] for _ in range(4)]
    assert not {"32", "33"} & set(units)


@pytest.mark.parametrize("path", ['"w.tm2"', "w.tm2", '""Please select a file""'])
def test_assign_wins_over_parameter(path, caplog):
    """Decks saved by trnsystor<=1.5.0 have unit 30 in every parameter."""
    deck = loads(*(deck_block(i, 30, f"ASSIGN {path} {29 + i}") for i in (1, 2, 3)))

    for model, unit in zip(deck.models, ["30", "31", "32"], strict=True):
        assert assigned_units(model) == [unit]
        assert written_parameter(model, "Logical unit") == unit
    assert caplog.text.count("do not match the parameters") == 2


def test_legacy_deck_with_other_defaults():
    """The ASSIGN unit of the first model is the parameter of the second one."""
    ctx = DeckContext()
    models = [load(name, ctx) for name in ("Type107-simplified", *["Type15-3"] * 2)]
    text = str(Deck("test", models=models, ctx=ctx))
    text = re.sub(r"^30( +! \d+ Logical unit for)", r"20\1", text, flags=re.M)
    text = re.sub(r"^3[12]( +! \d+ Logical unit)", r"30\1", text, flags=re.M)

    deck = Deck.loads(text, proforma_root=INPUT_FILES)

    # The first two are left as is: they are distinct, and could be right.
    assert [assigned_units(m) for m in deck.models] == [["20"], ["31"], ["32"]]


def test_assign_before_its_unit(caplog):
    """The parser attaches an ASSIGN statement to the unit that precedes it."""
    deck = loads(
        'ASSIGN "a.tm2" 30\n' + deck_block(1, 30, 'ASSIGN "b.tm2" 31'),
        deck_block(2, 31, None),
    )
    assert [assigned_units(m) for m in deck.models] == [["30"], ["31"]]
    assert "ASSIGN" not in caplog.text


def test_assign_before_each_unit():
    """Each unit takes its statement back from the unit that precedes it."""
    deck = loads(
        deck_block(1, 30, 'ASSIGN "b.tm2" 31'),
        deck_block(2, 31, 'ASSIGN "c.tm2" 32'),
        deck_block(3, 32, None),
    )
    assert [assigned_units(m) for m in deck.models] == [["30"], ["31"], ["32"]]


def test_permuted_logical_units_are_not_swapped():
    deck = loads(
        deck_block(1, 31, 'ASSIGN "a.tm2" 30'), deck_block(2, 30, 'ASSIGN "b.tm2" 31')
    )
    assert [assigned_units(m) for m in deck.models] == [["31"], ["30"]]


def test_misread_parameter_of_a_cycle_is_not_trusted(caplog):
    """TRNSYS interleaves the rows of a cycle, so parameters can be misplaced."""
    channels = ["1", "1", "0", "1"] * 3
    block = [
        "UNIT 1 TYPE 9 Reader",
        "*$UNIT_NAME Reader",
        r"*$MODEL .\Type9c.xml",
        "*$POSITION 100 100",
        "*$LAYER Main",
        "PARAMETERS 18",
        *("5", "0", "3", "1", *channels, "41", "-1"),
        'ASSIGN "data.txt" 41',
    ]
    (model,) = loads("\n".join(block)).models
    assert assigned_units(model) == ["41"]
    assert written_parameter(model, "Logical unit for input file") == "41"


def test_loading_warns_on_shared_logical_unit(caplog):
    deck = loads(deck_block(1, 35, None), deck_block(2, 35, None))
    assert [assigned_units(m) for m in deck.models] == [["35"], ["35"]]
    assert "logical unit(s) 35" in caplog.text


def test_undeclared_unit_is_reported(caplog):
    loads(deck_block(1, "lu", None))
    assert "Check the logical units of its external files" in caplog.text


@pytest.mark.parametrize("first", [30, 31])
def test_allocated_unit_avoids_the_parameters_of_later_units(first):
    deck = loads(deck_block(1, "lu", None), deck_block(2, first, None))
    units = [assigned_units(m)[0] for m in deck.models]
    assert units[1] == str(first)
    assert units[0] != units[1]
    deck = loads(deck_block(1, first, None), deck_block(2, "lu", None))
    units = [assigned_units(m)[0] for m in deck.models]
    assert units[0] == str(first)
    assert units[0] != units[1]


@pytest.mark.parametrize(
    ("payload", "path", "unit"),
    [
        ('"my file 1.tm2" 30', "my file 1.tm2", 30),
        ("w.tm2 30 ! comment 5", "w.tm2", 30),
        ("weather 2020.tm2 30", "weather 2020.tm2", 30),
        ("weather 2020 30", "weather 2020", 30),
    ],
)
def test_parse_assign(payload, path, unit):
    (block,) = parse(f"UNIT 1 TYPE 15 W\nASSIGN {payload}\nEND\n").units
    (file,) = block.external_files
    assert (file.path, file.logical_unit) == (path, unit)


OTHER_UNITS = [
    "UNIT 2 TYPE 146 Fan\n*$UNIT_NAME Fan\n*$MODEL .\\Type146.xml\n",
    "UNIT 2 TYPE 999 Unknown\n*$UNIT_NAME Unknown\n",
]


@pytest.mark.parametrize("other", OTHER_UNITS)
@pytest.mark.parametrize("unit", [30, 40])
def test_statement_of_the_next_unit_is_not_applied(unit, other):
    """Statements can be above units, and before the first one."""
    text = f'ASSIGN "a" {unit}\n' + deck_block(1, unit, 'ASSIGN "o" 60')
    model = loads(text, other).models[0]
    assert assigned_units(model) == [str(unit)]


@pytest.mark.parametrize("other", OTHER_UNITS)
def test_only_default_parameters_are_repaired(other, caplog):
    """Without any statement for its unit, the parameter must be the default."""
    model = loads(deck_block(1, 40, 'ASSIGN "o" 77'), other).models[0]
    assert assigned_units(model) == ["40"]
    assert "[77]" in caplog.text


def test_statement_that_cannot_be_told_from_an_old_deck(caplog):
    """Known limit: this could be the statement of the unknown unit below."""
    model = loads(deck_block(1, 30, 'ASSIGN "o" 77'), OTHER_UNITS[1]).models[0]
    assert assigned_units(model) == ["77"]
    assert "do not match the parameters" in caplog.text


def test_statement_left_for_the_file_without_parameter(tmp_path, ctx):
    two_file_model(tmp_path, ctx, "<parameter/>")
    block = deck_block(1, 41, None)
    block += '\nASSIGN "second.txt" 50\nASSIGN "w.tm2" 41'
    text = f"VERSION 18\nSIMULATION 0 8760 1\n{block}\nEND\n"
    (model,) = Deck.loads(text, proforma_root=tmp_path).models
    assert assigned_units(model) == ["41", "50"]
    assert written_parameter(model, "Logical unit") == "41"


def test_units_with_the_same_number():
    """The last one is kept, with its own values."""
    deck = loads(deck_block(1, 44), deck_block(1, 45))
    assert [assigned_units(m) for m in deck.models] == [["45"]]


@pytest.mark.parametrize("keyword", ["CONSTANTS", "EQUATIONS"])
@pytest.mark.parametrize("assign", [None, 'ASSIGN "w.tm2" 45'])
def test_named_parameter_is_kept(keyword, assign):
    deck = loads(f"{keyword} 1\nlu = 45\n", deck_block(1, "lu", assign))
    for _ in range(2):
        (model,) = (m for m in deck.models if isinstance(m, TrnsysModel))
        assert written_parameter(model, "Logical unit") == "lu"
        assert assigned_units(model) == ["45"]
        deck = Deck.loads(str(deck), proforma_root=INPUT_FILES)


def test_statement_gives_the_unit_of_an_unknown_name():
    deck = loads(deck_block(1, "lu", 'ASSIGN "w.tm2" 45'))
    assert assigned_units(deck.models[0]) == ["45"]
    assert written_parameter(deck.models[0], "Logical unit") == "45"


@pytest.mark.parametrize(
    ("parameters", "assigned", "expected"),
    [
        ((30, 5), (31, 32), ["31", "32"]),  # trnsystor<=1.5.0
        ((30, 31), (31, 32), ["32", "31"]),  # trnsystor<=1.5.0, partial overlap
        ((41, 40), (40, 41), ["41", "40"]),  # consistent, in another order
        ((41, -1), (41,), ["41"]),  # consistent, second file disabled
        ((41, -1), (41, 42), ["41"]),  # a disabled file stays disabled
        ((30, 5), (40,), ["30", "5"]),  # ambiguous
        ((41, 5), (50, 60), ["41", "5"]),  # ambiguous: left as is
    ],
)
def test_load_unit_with_two_files(tmp_path, ctx, parameters, assigned, expected):
    tag = "<parameter>Tilted Surface Radiation Mode</parameter>"
    two_file_model(tmp_path, ctx, tag)
    block = deck_block(1, parameters[0], None).split("\n")
    block[8] = str(parameters[1])
    block += [f'ASSIGN "{unit}.txt" {unit}' for unit in assigned]
    # Another unit, without a readable logical unit, must not make a difference.
    text = "VERSION 18\nSIMULATION 0 8760 1\n" + "\n".join(block) + "\n\n"
    text += deck_block(2, "lu", None) + "\nEND\n"

    deck = Deck.loads(text, proforma_root=tmp_path)

    assert assigned_units(deck.models[0]) == expected


@pytest.mark.parametrize("name", ["Type15-3", "Type25c"])
def test_disabled_file_survives_a_round_trip(ctx, name):
    model = load(name, ctx)
    model.external_files[0].logical_unit = -1
    deck = Deck("test", models=[model], ctx=ctx)

    (again,) = Deck.loads(str(deck), proforma_root=INPUT_FILES).models

    assert written_parameter(again, "Logical unit") == "-1"
    assert assigned_units(again) == []


def test_out_of_bounds_message_with_infinite_bound(ctx):
    model = load("Type15-3", ctx)
    with pytest.raises(ValueError, match=r"10 .*<= value <= inf"):
        model.parameters[LOGICAL_UNIT] = -1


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
