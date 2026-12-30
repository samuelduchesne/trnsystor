"""Logical units of external files: user edits, allocation and deck loading (#26)."""

import pickle
import re
from pathlib import Path

import pytest

from trnsystor.context import DeckContext
from trnsystor.deck import Deck
from trnsystor.externalfile import ExternalFile
from trnsystor.parsing.parser import parse
from trnsystor.statement import Constant, Equation
from trnsystor.trnsysmodel import MetaData, TrnsysModel

INPUT_FILES = Path("tests/input_files")
LOGICAL_UNIT = "Logical_unit"
MODE = "Tilted Surface Radiation Mode"


@pytest.fixture
def ctx():
    return DeckContext()


def load(name, ctx):
    return TrnsysModel.from_xml(INPUT_FILES / f"{name}.xml", ctx=ctx)


def user_file(unit, parameter="Logical unit"):
    return ExternalFile("Weather?", "mine.epw", [], parameter, "no", iter([unit]))


def assigned(model):
    """Return the units written on the ASSIGN lines of the model."""
    return [
        int(u) for u in re.findall(r'^ASSIGN\s+".*"\s+(\S+)$', to_text(model), re.M)
    ]


def written(model, name="Logical unit"):
    """Return the value written in the PARAMETERS block for parameter `name`."""
    pattern = rf"^(\S+)\s+! \d+ {re.escape(name)}$"
    return re.search(pattern, to_text(model), re.M).group(1)


def to_text(model):
    return model._to_deck()


def edited_proforma(tmp_path, name, *replacements):
    """Write a copy of a proforma with some text replaced, and return its path."""
    xml = (INPUT_FILES / f"{name}.xml").read_text()
    for old, new in replacements:
        assert old in xml
        xml = xml.replace(old, new)
    path = tmp_path / f"{name}.xml"
    path.write_text(xml)
    return path


def two_file_proforma(tmp_path, parameter):
    """Write a Type15-3 with a second external file that designates `parameter`."""
    second = (
        "<externalFile><question>Second?</question><answer>b.txt</answer>"
        f"<answers/><parameter>{parameter}</parameter><designate>no</designate>"
        "</externalFile></externalFiles>"
    )
    return edited_proforma(tmp_path, "Type15-3", ("</externalFiles>", second))


def proforma_with_range(tmp_path, low, high, default):
    """Write a Type15-3 with another range and default for its logical unit."""
    old = "<min>10</min>\n            <max>+Inf</max>"
    new = f"<min>{low}</min><max>{high}</max>"
    xml = (INPUT_FILES / "Type15-3.xml").read_text()
    head, tail = xml.split("<name>Logical unit</name>")
    assert old in tail
    tail = tail.replace(old, new, 1).replace(
        "<default>30</default>", f"<default>{default}</default>", 1
    )
    path = tmp_path / "Type15-3.xml"
    path.write_text(f"{head}<name>Logical unit</name>{tail}")
    return path


# -- Files supplied by the user ------------------------------------------------


@pytest.mark.parametrize("by_index", [True, False])
def test_user_file_is_linked_to_its_parameter(ctx, by_index):
    model = load("Type15-3", ctx)
    question = next(iter(model.external_files))
    file = user_file(47)
    model.external_files[0 if by_index else question] = file

    # Setting another parameter must not bring back the file of the proforma.
    for _ in range(2):
        assert list(model.external_files) == [question]
        assert '"mine.epw"' in to_text(model)
        assert (written(model), assigned(model)) == ("47", [47])
        model.parameters["Number_of_surfaces"] = 2

    file.logical_unit = 50
    assert (written(model), assigned(model)) == ("50", [50])


def test_user_file_does_not_take_a_unit_in_use(ctx):
    load("Type15-3", ctx)
    model = load("Type15-3", ctx)
    model.external_files[0] = user_file(30)
    assert (written(model), assigned(model)) == ("31", [31])


@pytest.mark.parametrize("parameter", ["Logical unit", MODE, ""])
def test_file_of_another_model_is_copied(tmp_path, ctx, parameter):
    first = TrnsysModel.from_xml(two_file_proforma(tmp_path, parameter), ctx=ctx)
    second = load("Type15-3", ctx)
    second.external_files["new"] = first.external_files[1]
    second.external_files["mine"] = second.external_files[0]

    units = assigned(first) + assigned(second)
    assert len(units) == 5
    assert len(set(units)) == 5
    assert int(written(first)) == assigned(first)[0]
    assert int(written(second)) == assigned(second)[0]


def test_new_file_for_a_free_parameter(ctx):
    model = load("Type15-3", ctx)
    del model.external_files["Which_file_contains_the_Energy_weather_data_"]
    model.external_files["new"] = user_file(44)
    assert (written(model), assigned(model)) == ("44", [44])


def test_copy_of_the_collection_does_not_change_the_model(ctx):
    model = load("Type15-3", ctx)
    files = model.external_files.copy()
    files["new"] = user_file(47)
    assert next(iter(files.values())) is model.external_files[0]
    assert (written(model), assigned(model)) == ("30", [30])


# -- Allocation ----------------------------------------------------------------


def test_allocation_beyond_an_exhausted_range(tmp_path, ctx):
    xml = edited_proforma(tmp_path, "Type9c", ("<max>999</max>", "<max>32</max>"))
    models = [TrnsysModel.from_xml(xml, ctx=ctx) for _ in range(5)]
    models.append(models[0].copy())
    assert [assigned(m) for m in models] == [[30 + i] for i in range(6)]
    assert [written(m, "Logical unit for input file") for m in models] == [
        str(30 + i) for i in range(6)
    ]


@pytest.mark.parametrize(("low", "high", "default"), [(30, 30, 30), (12, 12, 12)])
def test_narrow_range(tmp_path, ctx, low, high, default):
    path = proforma_with_range(tmp_path, low, high, default)
    models = [TrnsysModel.from_xml(path, ctx=ctx) for _ in range(2)]
    units = [assigned(m)[0] for m in models]
    assert units[0] != units[1]
    assert [written(m) for m in models] == [str(u) for u in units]


@pytest.mark.parametrize("default", [-1, 0])
def test_optional_file_is_disabled_by_default(tmp_path, ctx, default):
    path = proforma_with_range(tmp_path, -1, 999, default)
    model = TrnsysModel.from_xml(path, ctx=ctx)
    updated = load("Type15-3", ctx)
    updated.update_meta(MetaData.from_xml(path))
    text = str(Deck("test", models=[model], ctx=ctx))
    (loaded,) = Deck.loads(text, proforma_root=tmp_path).models
    without = re.sub(r"^PARAMETERS 9\n(.+\n){9}", "", text, flags=re.M)
    (unset,) = Deck.loads(without, proforma_root=tmp_path).models
    for each in (model, model.copy(), updated, loaded, unset):
        assert (written(each), assigned(each)) == (str(default), [])

    # Giving a unit or a file enables it
    model.parameters[LOGICAL_UNIT] = 40
    assert (written(model), assigned(model)) == ("40", [40])
    assert assigned(model.copy()) not in ([], [40])
    updated.external_files[0] = user_file(47)
    assert (written(updated), assigned(updated)) == ("47", [47])


# -- Parameters set to an equation ---------------------------------------------


@pytest.mark.parametrize("symbol", [Equation, Constant])
def test_variable_is_not_a_logical_unit(ctx, symbol):
    """The current value of an output is a number, but it varies."""
    output = load("Type146", ctx).outputs[0]
    model = load("Type15-3", ctx)
    kwargs = {"ctx": ctx} if symbol is Constant else {}
    model.parameters[LOGICAL_UNIT].value = symbol("lu", output, **kwargs)
    with pytest.raises(ValueError, match="Logical unit.*constant integer"):
        to_text(model)


@pytest.mark.parametrize("value", [55, 55.0, "55"])
def test_numeric_equation_is_a_logical_unit(ctx, value):
    model = load("Type15-3", ctx)
    model.parameters[LOGICAL_UNIT].value = Equation("lu", value)
    assert (written(model), assigned(model)) == ("lu", [55])


# -- Deck loading --------------------------------------------------------------


def block(unit, *logical_units, assign=()):
    """Return a Type15-3 unit. A second unit goes to the third parameter."""
    lu, mode = (*logical_units, 5)[:2]
    lines = [
        f"UNIT {unit} TYPE 15 Weather",
        "*$UNIT_NAME Weather",
        r"*$MODEL .\Type15-3.xml",
        "*$POSITION 100 100",
        "*$LAYER Main",
        "PARAMETERS 9",
        *("3", str(lu), str(mode), "0.2", "0.7", "1", "1", "0", "0"),
        *(f'ASSIGN "{u}.tm2" {u}' for u in assign),
    ]
    return "\n".join(lines) + "\n"


TYPE999 = "UNIT 9 TYPE 999 Other\n"


def loads(*blocks, root=INPUT_FILES):
    header = "VERSION 18\nSIMULATION 0 8760 1\n"
    return Deck.loads(header + "\n".join(blocks) + "\nEND\n", proforma_root=root)


def units_of(deck):
    """Return the units of each model, checking they match its parameters."""
    models = [m for m in deck.models if isinstance(m, TrnsysModel) and m.external_files]
    for model in models:
        file = model.external_files[0]
        assert written(model, file.parameter) == str(file.logical_unit)
    return [assigned(m) for m in models]


def test_deck_of_version_1_5_0(ctx, caplog):
    """Only the parameters set to 30 are shared, so the last one (20) is kept."""
    names = ["Type15-3", "Type9c", "Type15-2", "Type15-3", "Type107-simplified"]
    models = [load(name, ctx) for name in names]
    text = str(Deck("test", models=models, ctx=ctx))
    assert units_of(Deck.loads(text, INPUT_FILES)) == [[u] for u in range(30, 35)]
    # Write the default of the proforma in every parameter, as v1.5.0 did
    text = re.sub(r"^3\d( +! \d+ Logical unit)", r"30\1", text, flags=re.M)
    text = re.sub(r"^30( +! \d+ Logical unit for the)", r"20\1", text, flags=re.M)
    parsed = parse(text).units
    assert [u.external_files[0].logical_unit for u in parsed] == [*range(30, 35)]
    assert [
        re.findall(r"^(\d+) +! \d+ Logical unit", b, re.M)
        for b in text.split("\nUNIT ")[1:]
    ] == [["30"]] * 4 + [["20"]]

    caplog.clear()
    deck = Deck.loads(text, proforma_root=INPUT_FILES)

    assert units_of(deck) == [[30], [31], [32], [33], [20]]
    assert caplog.text.count("is changed from 30") == 3
    assert units_of(Deck.loads(str(deck), INPUT_FILES)) == units_of(deck)


def test_repair_that_uncovers_another_shared_unit():
    deck = loads(
        *(block(i, p, assign=[29 + i]) for i, p in ((1, 30), (2, 30), (3, 31)))
    )
    assert units_of(deck) == [[30], [31], [32]]


@pytest.mark.parametrize("assign", [[], [40, 41]])
def test_shared_unit_without_one_assign_per_file(assign, caplog):
    deck = loads(block(1, 35, assign=assign), block(2, 35, assign=[35]))
    assert units_of(deck) == [[35], [35]]
    assert "share the logical unit(s) 35" in caplog.text


@pytest.mark.parametrize(
    "blocks",
    [
        # Statements above their unit: the parser gives them to the previous one
        [block(1, 41, assign=[42]), block(2, 42, assign=[30]), block(3, 30)],
        [block(1, 41, assign=[30]), block(2, 30, assign=[41])],
        [block(1, 41, assign=[77]), TYPE999 + 'ASSIGN "x" 30\n', block(3, 30)],
    ],
)
def test_valid_deck_is_not_modified(blocks, caplog):
    expected = [int(b.splitlines()[7]) for b in blocks if "TYPE 15" in b]
    deck = loads(*blocks)
    models = [m for m in deck.models if m._meta]  # Type999 has no proforma
    assert [assigned(m) for m in models] == [[u] for u in expected]
    for model, u in zip(models, expected, strict=True):
        values = parse(to_text(model)).units[0].parameters.values
        assert values == ("3", str(u), "5", "0.2", "0.7", "1", "1", "0", "0")
    assert "logical unit" not in caplog.text


@pytest.mark.parametrize(
    ("units", "assign", "expected"),
    [
        ((41, 30), (30, 41), [41, 30]),  # valid, in another order
        ((30, 41), (41, 42), [42, 41]),  # one of them has its statement
        ((30, 5), (41, 42), [41, 42]),
        ((30, 6), (41, 42), [30, 6]),  # the second one is not a default
        ((30, -1), (41,), [41]),  # a disabled file has no statement
        ((30, -1), (41, 42), [30]),  # ambiguous
    ],
)
def test_two_files_in_a_unit(tmp_path, units, assign, expected):
    """Unit 2 shares the logical unit 30."""
    two_file_proforma(tmp_path, MODE)
    deck = loads(
        block(1, *units, assign=assign),
        block(2, 30, 50, assign=[30, 50]),
        root=tmp_path,
    )
    assert units_of(deck) == [expected, [30, 50]]


def test_file_without_parameter_avoids_the_units_of_the_deck(tmp_path):
    two_file_proforma(tmp_path, "")
    deck = loads(block(1, 30, assign=[30]), block(2, 31, assign=[31]), root=tmp_path)
    units = [u for units in units_of(deck) for u in units]
    assert (units[0], units[2]) == (30, 31)
    assert len(set(units)) == 4


@pytest.mark.parametrize("name", ["Type9c", "Type15-3"])
def test_disabled_file_round_trips(ctx, name):
    model = load(name, ctx)
    parameter = model.external_files[0].parameter
    text = str(Deck("test", models=[model], ctx=ctx))
    text = re.sub(r"^30( +! \d+ Logical unit)", r"-1\1", text, flags=re.M)
    text = re.sub(r"^ASSIGN.*$", "", text, flags=re.M)
    for _ in range(2):
        deck = Deck.loads(text, proforma_root=INPUT_FILES)
        for each in (deck.models[0], deck.models[0].copy()):
            assert written(each, parameter) == "-1"
            assert "ASSIGN" not in to_text(each)
        text = str(deck)


def test_unit_outside_of_the_proforma_range_is_kept(ctx):
    model = load("Type9c", ctx)
    text = str(Deck("test", models=[model], ctx=ctx))
    text = re.sub(r"^30( +! \d+ Logical unit)", r"1000\1", text, flags=re.M)
    assert units_of(Deck.loads(text, proforma_root=INPUT_FILES)) == [[1000]]


@pytest.mark.parametrize("keyword", ["CONSTANTS", "EQUATIONS"])
def test_named_unit_is_kept(keyword):
    deck = loads(f"{keyword} 1\nlu = 45\n", block(1, "LU", assign=[45]))
    for _ in range(2):
        (model,) = (m for m in deck.models if isinstance(m, TrnsysModel))
        for each in (model, model.copy()):
            assert (written(each), assigned(each)) == ("lu", [45])
        assert assigned(load("Type15-3", deck._ctx)) != [45]
        deck = Deck.loads(str(deck), proforma_root=INPUT_FILES)


@pytest.mark.parametrize("name", ["lu", "foo"])
def test_loaded_name_that_cannot_be_evaluated(name):
    """The deck stays writable, with the unit of its own ASSIGN line."""
    constants = "CONSTANTS 2\nbase = 30\nlu = base + 1\n"
    deck = loads(constants, block(1, name, assign=[31]), block(2, 40, assign=[40]))
    for _ in range(2):
        model = deck.models.iloc[1]
        for each in (model, model.copy()):
            assert (written(each), assigned(each)) == (name, [31])
        assert assigned(load("Type15-3", deck._ctx)) not in ([31], [40])
        deck = Deck.loads(str(deck), proforma_root=INPUT_FILES)

    # The unit follows the symbol once it has a value
    model.parameters[LOGICAL_UNIT].value.equals_to = 60
    assert assigned(model) == [60]

    # The unit of the deck is not that of another equation
    model.parameters[LOGICAL_UNIT].value = Equation("other", "foo + 1")
    with pytest.raises(ValueError, match="Cannot resolve logical unit"):
        to_text(model)


def test_loaded_name_without_any_known_unit(caplog):
    """There is no statement in the unit, hence none is written."""
    (model,) = loads(block(1, "foo")).models
    assert (written(model), assigned(model)) == ("foo", [])
    assert "'foo'" in caplog.text


def test_loaded_name_with_two_files(tmp_path):
    two_file_proforma(tmp_path, MODE)
    (model,) = loads(block(1, "foo", 40, assign=[40, 41]), root=tmp_path).models
    assert assigned(model) == [41, 40]


def test_unit_shared_on_purpose_is_kept(caplog):
    """Version 1.5.0 only wrote defaults (30): this deck is from someone else."""
    deck = loads(block(1, 35, assign=[35]), block(2, 35, assign=[50]))
    assert units_of(deck) == [[35], [35]]
    assert "share the logical unit(s) 35" in caplog.text


def test_added_models_avoid_statements_of_no_known_file():
    """Also within the bounds of Type9c, once the counter is above them."""
    deck = loads('ASSIGN "y" 31\n', block(1, 1000), TYPE999 + 'ASSIGN "x" 30\n')
    deck._ctx.file_counter = iter([1001, 1002])
    assert assigned(load("Type9c", deck._ctx)) == [32]
    assert pickle.dumps(deck._ctx.reserved_units)


def test_added_models_avoid_the_units_of_the_deck():
    deck = loads(block(1, 32), block(2, 33), TYPE999 + 'ASSIGN "x" 34\n')
    units = [assigned(load("Type15-3", deck._ctx))[0] for _ in range(4)]
    assert len(set(units)) == 4
    assert not {32, 33, 34} & set(units)


@pytest.mark.parametrize("last", [44, 45])
def test_units_with_the_same_number(last):
    """The last one is kept, with its own values."""
    fan = "UNIT 1 TYPE 146 Fan\n*$MODEL .\\Type146.xml\nINPUTS 1\n0,0\n99\n"
    deck = loads(fan, block(1, 44, assign=[44]), block(1, last, assign=[last]))
    assert units_of(deck) == [[last]]
    (model,) = deck.models
    assert 99 not in [v.value.m for v in model.initial_input_values.values()]


@pytest.mark.parametrize("name", ["Case600h10", "test_deck"])
def test_decks_of_the_repository_keep_their_units(name):
    path = INPUT_FILES / f"{name}.dck"
    parsed = {
        u.unit.unit_number: u for u in parse(path.read_text(errors="replace")).units
    }
    deck = Deck.loads(path.read_text(errors="replace"), proforma_root=INPUT_FILES)
    for model in deck.models:
        if not isinstance(model, TrnsysModel):
            continue
        for file in model.external_files.values():
            index = list(model.parameters).index(file._binding[1])
            raw = parsed[model.unit_number].parameters.values[index]
            assert file.logical_unit == int(raw)


@pytest.mark.parametrize(
    ("payload", "path", "unit"),
    [
        ('"my file 1.tm2" 30', "my file 1.tm2", 30),
        ('""Please select" 30', "Please select", 30),
        ('"a.txt" 30 40', "a.txt", 30),
        ("w.tm2 30 ! comment 5", "w.tm2", 30),
        ("weather 2020.tm2 30", "weather 2020.tm2", 30),
        ("weather 2020 30", "weather 2020", 30),
    ],
)
def test_parse_assign(payload, path, unit):
    (parsed,) = parse(f"UNIT 1 TYPE 15 W\nASSIGN {payload}\nEND\n").units
    (file,) = parsed.external_files
    assert (file.path, file.logical_unit) == (path, unit)


# -- Regression guards ---------------------------------------------------------


def test_models_and_decks_can_be_pickled(ctx):
    model = load("Type15-3", ctx)
    assert pickle.dumps(model)
    assert pickle.dumps(Deck("test", models=[model], ctx=ctx))
    assert pickle.dumps(loads(block(1, 32, assign=[32])))


def test_update_meta_keeps_connections_and_link_styles(ctx):
    weather, fan = load("Type15-3", ctx), load("Type146", ctx)
    weather.connect_to(fan, mapping={0: 0}, link_style_kwargs={"color": "red"})
    styles = weather.link_styles
    weather.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    fan.update_meta(MetaData.from_xml(INPUT_FILES / "Type146.xml"))
    assert fan.inputs[0].predecessor is weather.outputs[0]
    assert "\n1,1 " in to_text(fan)
    assert len(styles) == 1
    assert weather.link_styles[0] is styles[0]


@pytest.mark.parametrize("name", [LOGICAL_UNIT, "Number_of_surfaces"])
def test_model_with_an_unknown_parameter_does_not_affect_others(ctx, name):
    other, model = load("Type15-3", ctx), load("Type15-3", ctx)
    model.parameters[name].value = Equation("n", "foo + 1")
    model._invalidate_cache()
    assert assigned(load("Type15-3", ctx)) == [32]
    assert assigned(other.copy()) == [33]


def test_copy_gets_a_new_unit(ctx):
    model = load("Type15-3", ctx)
    new = model.copy()
    assert (written(model), assigned(model)) == ("30", [30])
    assert (written(new), assigned(new)) == ("31", [31])


def test_models_created_after_update_meta(ctx):
    model = load("Type9c", ctx)
    model.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    assert written(model) == str(assigned(model)[0])
    other = load("Type15-3", ctx)
    assert assigned(other) != assigned(model)


@pytest.mark.parametrize(
    ("name", "size", "output"),
    [
        ("Type647", "Number_of_Outlet_Ports", "Outlet_Flowrate_4"),
        ("TYPE24", None, "Result_of_integration_4"),
    ],
)
def test_update_meta_keeps_connections_of_repeated_variables(ctx, name, size, output):
    model, fan = load(name, ctx), load("Type146", ctx)
    if size:
        model.parameters[size] = 5
    else:
        model.outputs["How_many_inputs_should_be_integrated_"] = 5
    model.outputs[output].connect_to(fan.inputs[0])

    model.update_meta(MetaData.from_xml(INPUT_FILES / f"{name}.xml"))
    assert fan.inputs[0].predecessor is model.outputs[output]

    n_outputs, cls = len(model.outputs), model.type_number
    with pytest.raises(ValueError, match="missing a connected variable"):
        model.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))
    assert (len(model.outputs), model.type_number) == (n_outputs, cls)
    assert fan.inputs[0].predecessor is model.outputs[output]


def test_failed_update_meta_leaves_the_model_unchanged(ctx, monkeypatch):
    weather, fan = load("Type15-3", ctx), load("Type146", ctx)
    weather.connect_to(fan, mapping={0: 0})
    weather.parameters["Number_of_surfaces"] = 2
    meta, parameters, before = weather._meta, weather.parameters, to_text(weather)

    def fail(*args):
        raise RuntimeError("broken")

    monkeypatch.setattr(TrnsysModel, "_keep_cycle_sizes", fail)
    with pytest.raises(RuntimeError, match="broken"):
        weather.update_meta(MetaData.from_xml(INPUT_FILES / "Type15-3.xml"))

    assert weather._meta is meta
    assert weather.parameters is parameters
    assert to_text(weather) == before
    assert fan.inputs[0].predecessor is weather.outputs[0]


@pytest.mark.parametrize("keyword", ["CONSTANTS", "EQUATIONS"])
def test_repr_of_a_named_unit(keyword):
    deck = loads(f"{keyword} 1\nlu = 45\n", block(1, "lu", assign=[45]))
    model = deck.models.iloc[1]
    assert '"Logical_unit": lu\n' in repr(model.parameters)
    model.parameters[MODE.replace(" ", "_")] = Equation("mode", 5)
    assert '"Tilted_Surface_Radiation_Mode": mode\n' in repr(model.parameters)


@pytest.mark.parametrize("symbol", [Equation, Constant])
@pytest.mark.parametrize(
    "name", ["inputs", "outputs", "initial_input_values", "derivatives"]
)
def test_repr_of_a_symbol_in_other_collections(ctx, name, symbol):
    model = load("Type4a" if name == "derivatives" else "Type146", ctx)
    variables = getattr(model, name)
    variables[0].value = symbol("sym", 5)
    assert ": sym\n" in repr(variables)


def test_loading_in_a_context_warns_about_units_of_other_models(ctx, caplog):
    """The parameters of the deck are trusted, so nothing is renumbered."""
    existing = load("Type15-3", ctx)
    text = "\n".join([block(7, 30, assign=[30]), block(8, 41, assign=[41]), "END\n"])
    first = Deck.loads(text, proforma_root=INPUT_FILES, ctx=ctx)
    assert units_of(first) == [[30], [41]]
    assert assigned(existing) == [30]
    assert caplog.text.count("logical unit 30") == 1
    assert "[7]Type15" in caplog.text
    assert repr(existing) in caplog.text
    assert "logical unit 41" not in caplog.text

    second = Deck.loads(text, proforma_root=INPUT_FILES, ctx=ctx)
    assert units_of(second) == [[30], [41]]
    assert "logical unit 41" in caplog.text


def test_units_reserved_by_fortran_are_not_allocated(tmp_path, ctx):
    path = proforma_with_range(tmp_path, 1, 31, 30)
    models = [TrnsysModel.from_xml(path, ctx=ctx) for _ in range(5)]
    assert [assigned(m) for m in models] == [[30 + i] for i in range(5)]
    models[0].external_files[0] = user_file(12)  # unless the user asks for it
    models[1].external_files[0] = user_file(12)
    assert [assigned(m) for m in models[:2]] == [[12], [30]]


@pytest.mark.parametrize("size", ["150", "n"])  # above the maximum, and a name
@pytest.mark.parametrize(
    ("ninth", "assign", "expected"),
    [("1", [45], 45), ("77", [45], 45), ("1", [], 30), ("77", [], 30)],
)
def test_parameters_that_do_not_match_the_proforma(
    caplog, size, ninth, assign, expected
):
    """The position of the logical unit is unknown when a cycle isn't resized."""
    values = ["5", "0", size, "1", *["1", "1", "0", "1"], ninth, *["1"] * 7, "45", "-1"]
    lines = ["UNIT 1 TYPE 9 Reader", r"*$MODEL .\Type9c.xml"]
    lines += [f"PARAMETERS {len(values)}", *values]
    lines += [f'ASSIGN "data.txt" {u}' for u in assign]
    deck = loads("\n".join(lines) + "\n")
    assert units_of(deck) == [[expected]]
    assert "18 parameters" in caplog.text


def test_equation_by_index_skips_questions():
    """An equation assigned by position replaces the slot a value would."""
    model = TrnsysModel.from_xml("tests/input_files/Type14h.xml")
    params = model.parameters
    names = list(params)
    (question,) = [key for key in params.data if key not in names]
    # put the question first, so that raw and visible positions differ
    params.data = {question: params.data[question], **params.data}

    params[0] = Equation.from_expression("x = 1")

    assert isinstance(params.data[names[0]], Equation)
    assert not isinstance(params.data[question], Equation)
