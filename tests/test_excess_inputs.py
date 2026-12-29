"""Tests for unconnected, variable-count inputs in the deck (issue #28)."""

from pathlib import Path

import pytest

from trnsystor.controlcards import ControlCards
from trnsystor.deck import Deck
from trnsystor.statement import NoCheck
from trnsystor.trnsysmodel import TrnsysModel

INPUT_FILES = "tests/input_files"
PRINTER_QUESTION = "How_many_variables_are_to_be_printed_by_this_component_"
INTEGRATOR_QUESTION = "How_many_inputs_should_be_integrated_"


@pytest.fixture
def pipe():
    return TrnsysModel.from_xml(f"{INPUT_FILES}/Type951.xml")


def _model(xml, question=None, n=None):
    model = TrnsysModel.from_xml(f"{INPUT_FILES}/{xml}")
    if question is not None:
        model.inputs[question] = n
    return model


def _input_rows(model):
    """Return the declared INPUTS count and the connection of each row."""
    head, *rows = str(model.inputs).splitlines()
    return int(head.split()[1]), [row.split()[0] for row in rows]


def _initial_rows(model):
    """Return the initial values and the input name of each row."""
    rows = str(model.initial_input_values).splitlines()[1:]
    return [tuple(part.strip() for part in row.split("!")) for row in rows]


def test_printer_drops_trailing_unconnected_inputs(pipe):
    printer = _model("Type25c.xml", PRINTER_QUESTION, 6)
    for i in range(3):
        pipe.outputs[i].connect_to(printer.inputs[i])

    count, rows = _input_rows(printer)
    unit = pipe.unit_number
    assert count == 3
    assert rows == [f"{unit},1", f"{unit},2", f"{unit},3"]
    assert [name[-2:] for _, name in _initial_rows(printer)] == ["-1", "-2", "-3"]
    # Only the deck is trimmed: the model still accepts more connections.
    assert printer.inputs.size == 6
    pipe.outputs[3].connect_to(printer.inputs[5])
    assert _input_rows(printer)[0] == 6


def test_printer_keeps_unconnected_input_between_connected_ones(pipe):
    printer = _model("Type25c.xml", PRINTER_QUESTION, 5)
    pipe.outputs[0].connect_to(printer.inputs[0])
    pipe.outputs[1].connect_to(printer.inputs[2])
    for i in range(3):
        printer.initial_input_values[i] = f"label{i + 1}"

    count, rows = _input_rows(printer)
    unit = pipe.unit_number
    assert count == 3
    assert rows == [f"{unit},1", "0,0", f"{unit},2"]
    assert [value for value, _ in _initial_rows(printer)] == [
        "label1",
        "label2",
        "label3",
    ]


def test_fully_connected_printer_is_unchanged(pipe):
    printer = _model("Type25c.xml", PRINTER_QUESTION, 2)
    for i in range(2):
        pipe.outputs[i].connect_to(printer.inputs[i])

    assert _input_rows(printer)[0] == 2
    assert len(_initial_rows(printer)) == 2


def test_printer_without_connections_keeps_minimum_size():
    printer = _model("Type25c.xml", PRINTER_QUESTION, 4)

    assert _input_rows(printer) == (1, ["0,0"])
    assert len(_initial_rows(printer)) == 1


def test_printer_keeps_input_with_custom_initial_value(pipe):
    printer = _model("Type25c.xml", PRINTER_QUESTION, 6)
    pipe.outputs[0].connect_to(printer.inputs[0])
    printer.initial_input_values[3] = "custom"

    assert _input_rows(printer) == (4, [f"{pipe.unit_number},1"] + ["0,0"] * 3)
    assert [value for value, _ in _initial_rows(printer)] == [
        "label",
        "label",
        "label",
        "custom",
    ]


def test_numeric_sink_keeps_input_with_custom_initial_value(tmp_path):
    """An unconnected input is held at its initial value by TRNSYS."""
    xml = Path(f"{INPUT_FILES}/Type25c.xml").read_text()
    xml = xml.replace("<type>string</type>", "<type>real</type>", 1)
    xml = xml.replace("<default>label</default>", "<default>0</default>", 1)
    path = tmp_path / "sink.xml"
    path.write_text(xml)
    sink = TrnsysModel.from_xml(path)
    sink.inputs[PRINTER_QUESTION] = 5
    assert _input_rows(sink)[0] == 1

    sink.inputs["Input_to_be_printed_3"] = 20
    assert _input_rows(sink)[0] == len(_initial_rows(sink)) == 3


def test_type_with_same_proforma_shape_is_not_trimmed(tmp_path):
    """A parameter of an unknown type may repeat the number of inputs."""
    xml = Path(f"{INPUT_FILES}/Type25c.xml").read_text()
    path = tmp_path / "Type225.xml"
    path.write_text(xml.replace("<type>25</type>", "<type>225</type>", 1))
    sink = TrnsysModel.from_xml(path)
    sink.inputs[PRINTER_QUESTION] = 6

    assert sink.type_number == 225
    assert _input_rows(sink) == (6, ["0,0"] * 6)
    assert len(_initial_rows(sink)) == 6


def test_type_number_of_printer_loaded_from_deck():
    text = str(Deck("test", models=[_model("Type25c.xml", PRINTER_QUESTION, 4)]))
    (printer,) = Deck.loads(text, proforma_root=INPUT_FILES).models
    printer.inputs[PRINTER_QUESTION] = 4

    assert printer.type_number == 25
    assert _input_rows(printer)[0] == 1


def test_minimum_size_does_not_count_fixed_inputs(tmp_path):
    xml = Path(f"{INPUT_FILES}/Type25c.xml").read_text()
    variable = xml[xml.index("<variable>") : xml.index("</variable>")] + "</variable>"
    fixed = "".join(
        variable.replace("Input to be printed", f"Fixed {i}").replace(
            "<order>1</order>", f"<order>{i}</order>"
        )
        for i in (1, 2)
    )
    xml = xml.replace(
        variable, fixed + variable.replace("<order>1</order>", "<order>3</order>")
    )
    cycles = xml.index("<cycles>")
    xml = xml[:cycles] + xml[cycles:].replace("Row>1<", "Row>3<")
    path = tmp_path / "printer.xml"
    path.write_text(xml)
    printer = TrnsysModel.from_xml(path)
    printer.inputs[PRINTER_QUESTION] = 4

    assert _input_rows(printer)[0] == 3
    assert [name for _, name in _initial_rows(printer)] == [
        "Fixed 1",
        "Fixed 2",
        "Input to be printed-1",
    ]


def test_deck_keeps_inputs_named_by_nocheck(pipe):
    printer = _model("Type25c.xml", PRINTER_QUESTION, 6)
    other = _model("Type25c.xml", PRINTER_QUESTION, 6)
    for model in (printer, other):
        pipe.outputs[0].connect_to(model.inputs[0])
    cards = ControlCards.basic_template()
    cards.set_statement(NoCheck(inputs=[printer.inputs[4]]))
    deck = Deck("test", control_cards=cards, models=[pipe, printer, other])

    text = str(deck)
    assert f"{printer.unit_number}, 5" in text
    for model, size in ((printer, 5), (other, 1)):
        block = text[text.index(f"UNIT {model.unit_number} ") :]
        block = block[: block.index("*** External files")]
        inputs, initial_values = block.split("INPUTS ")[1].split("*** INITIAL")
        assert int(inputs.split()[0]) == size
        assert len(inputs.splitlines()) == size + 1
        assert initial_values.count("! Input to be printed") == size


@pytest.mark.parametrize(
    ("xml", "question", "n"),
    [
        # fixed inputs only
        ("Type951.xml", None, None),
        # one output per input: other units may refer to them by number
        ("TYPE24.xml", INTEGRATOR_QUESTION, 4),
        # parameters and the LABELS card refer to inputs by number
        ("Type46a.xml", PRINTER_QUESTION, 6),
        # input count is also declared by a parameter
        ("Type65d.xml", None, None),
        ("Type647.xml", None, None),
    ],
)
def test_other_types_keep_all_unconnected_inputs(xml, question, n):
    model = _model(xml, question, n)
    source = TrnsysModel.from_xml(f"{INPUT_FILES}/Type951.xml")
    source.outputs[0].connect_to(model.inputs[0])

    size = model.inputs.size
    assert size > 1
    count, rows = _input_rows(model)
    assert count == len(rows) == len(_initial_rows(model)) == size
    assert rows[1:] == ["0,0"] * (size - 1)
