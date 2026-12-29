import logging
from pathlib import Path

import pytest

from trnsystor.deck import Deck
from trnsystor.parsing.parser import parse

INPUT_FILES = "tests/input_files"


def _parse_deck():
    return Deck.read_file(
        Path("tests/input_files/test_deck.dck"), proforma_root="tests/input_files"
    )


def test_parse_is_reentrant():
    first = _parse_deck()
    second = _parse_deck()
    assert [type(m).__name__ for m in first.models] == [
        type(m).__name__ for m in second.models
    ]


# The 34 values of the unit reported in issue #25.
# fmt: off
ISSUE_25_VALUES = [
    "0", "0", "7", "0", "7", "0.2", "9", "0.2", "9", "0", "11", "0",
    "11", "0.1", "13", "0.1", "13", "0", "18", "0", "18", "0.1", "22", "0.1",
    "22", "0", "24", "0", "7", "0", "7", "0", "7", "0",
]
# fmt: on


def _unit_deck(type_number, body, *more):
    """Return a minimal deck holding one unit per (type_number, body) pair."""
    lines = ["VERSION 18", "SIMULATION 0 8760 1"]
    for unit, (type_, unit_body) in enumerate([(type_number, body), *more], start=1):
        lines += [f"UNIT {unit} TYPE {type_} Unit {unit}", unit_body]
    return "\n".join([*lines, "END", ""])


def _type14(values):
    return _unit_deck(14, "\n".join([f"PARAMETERS {len(values)}", *values]))


def _loads(text):
    return Deck.loads(text, proforma_root=INPUT_FILES)


def _parameter_values(model):
    return [float(p) for p in model.parameters.values() if not p._is_question]


class TestCycleQuestions:
    """Cycle sizes implied by the number of values (issue #25)."""

    def test_issue_25_unit(self, caplog):
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(ISSUE_25_VALUES)).models.iloc[1]

        assert model.parameters.size == 34
        assert _parameter_values(model) == [float(v) for v in ISSUE_25_VALUES]
        assert model.parameters[4].name == "Time at point-2"
        assert model.parameters[5].name == "Value at point-2"
        question = next(p for p in model.parameters.values() if p._is_question)
        assert int(question) == 16
        assert not caplog.records

    def test_issue_25_unit_roundtrip(self):
        """The serialized unit holds the values of the source, in order."""
        text = str(_loads(_type14(ISSUE_25_VALUES)))
        (unit,) = parse(text).units
        assert [float(v) for v in unit.parameters.values] == [
            float(v) for v in ISSUE_25_VALUES
        ]

    @pytest.mark.parametrize("unit_number", [9, 10, 11, 24])
    def test_type14_units_of_test_deck(self, unit_number):
        path = Path(INPUT_FILES, "test_deck.dck")
        source = next(
            u
            for u in parse(path.read_text(encoding="latin-1")).units
            if u.unit.unit_number == unit_number
        )
        expected = [float(v) for v in source.parameters.values]
        deck = _parse_deck()

        assert _parameter_values(deck.models.iloc[unit_number]) == expected
        saved = next(
            u for u in parse(str(deck)).units if u.unit.unit_number == unit_number
        )
        assert [float(v) for v in saved.parameters.values] == expected

    @pytest.mark.parametrize("n_points", [0, 101])
    def test_count_outside_of_proforma_bounds(self, n_points, caplog):
        """The deck wins over the proforma's minSize/maxSize, with a warning."""
        values = [str(v) for v in range(2 + 2 * n_points)]
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(values)).models.iloc[1]
        assert _parameter_values(model) == [float(v) for v in values]
        assert "outside of the proforma's range" in caplog.text

    def test_incomplete_cycle_warns(self, caplog):
        """No value is lost when the count is not a whole number of cycles."""
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(["0", "1", "2", "3", "4"])).models.iloc[1]
        assert _parameter_values(model)[:5] == [0, 1, 2, 3, 4]
        assert "Unit 1: the deck has 5 parameters but Type14 has 6" in caplog.text

    def test_excess_parameters_warn(self, caplog):
        body = "\n".join(["PARAMETERS 2", "4.19", "1"])
        with caplog.at_level(logging.WARNING):
            model = _loads(_unit_deck(647, body)).models.iloc[1]
        assert model.parameters.size == 1
        assert "Unit 1: the deck has 2 parameters but Type647 has 1" in caplog.text

    def test_unreadable_parameter_warns(self, caplog):
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(["0", "nPlots", "2", "3"])).models.iloc[1]
        assert _parameter_values(model) == [0, 0, 2, 3]
        assert "nPlots" in caplog.text

    def test_input_question(self):
        """The inputs of a printer are all connected, none to the question."""
        printer = _parse_deck().models.iloc[15]
        assert printer.inputs.size == 2
        assert [i.predecessor.one_based_idx for i in printer.inputs.values()] == [3, 6]

    def test_question_shared_between_roles(self):
        """Type24 asks one question for its inputs and its outputs."""
        integrator = "\n".join(
            [
                "*$MODEL TYPE24.tmf",
                "PARAMETERS 2",
                "24",
                "0",
                "INPUTS 3",
                "0,0 0,0 0,0",
                "1 2 3",
            ]
        )
        flow_diverter = "\n".join(
            ["PARAMETERS 1", "2", "INPUTS 4", "1,3 0,0 0,0 0,0", "0 0 0 0"]
        )
        deck = _loads(_unit_deck(24, integrator, (647, flow_diverter)))
        assert deck.models.iloc[1].inputs.size == 3
        assert [float(i) for i in deck.models.iloc[1].inputs.values()][:3] == [1, 2, 3]
        assert deck.models.iloc[2].inputs[0].predecessor.one_based_idx == 3
