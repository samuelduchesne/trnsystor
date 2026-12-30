import logging
import re
from pathlib import Path

import pytest

from trnsystor.deck import Deck
from trnsystor.parsing.parser import parse
from trnsystor.trnsysmodel import TrnsysModel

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


def _unit_deck(proforma, body, *more):
    """Return a minimal deck holding one unit per (proforma, body) pair.

    The proforma is named explicitly: a type number can match several files (e.g.
    Type14h.xml and Type146.xml).
    """
    lines = ["VERSION 18", "SIMULATION 0 8760 1"]
    for unit, (name, unit_body) in enumerate([(proforma, body), *more], start=1):
        type_number = re.match(r"type(\d+)", name, re.IGNORECASE).group(1)
        lines += [
            f"UNIT {unit} TYPE {type_number} Unit {unit}",
            f"*$MODEL {name}.tmf",
            unit_body,
        ]
    return "\n".join([*lines, "END", ""])


def _type14(values):
    return _unit_deck("Type14h", "\n".join([f"PARAMETERS {len(values)}", *values]))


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
        question = next(p for p in model.parameters.data.values() if p._is_question)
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
            model = _loads(_unit_deck("Type647", body)).models.iloc[1]
        assert model.parameters.size == 1
        assert "Unit 1: the deck has 2 parameters but Type647 has 1" in caplog.text

    def test_unreadable_parameter_warns(self, caplog):
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(["0", "nPlots", "2", "3"])).models.iloc[1]
        assert _parameter_values(model) == [0, 0, 2, 3]
        assert "nPlots" in caplog.text

    def test_out_of_bounds_parameter_warns(self, caplog):
        """A value out of a range with an infinite bound doesn't abort loading."""
        with caplog.at_level(logging.WARNING):
            model = _loads(_type14(["0", "0", "1", "5", "-2", "6"])).models.iloc[1]
        assert _parameter_values(model) == [0, 0, 1, 5, 1, 6]
        assert "Unit 1: parameter 5 (-2) is not set" in caplog.text
        assert "0 hr <= value <= inf hr" in caplog.text

    def test_out_of_bounds_initial_value_is_ignored(self):
        """Same as above, for the initial value of an input."""
        body = "PARAMETERS 1\n2\nINPUTS 4\n0,0 0,0 0,0 0,0\n20 -5 0.5 0.5"
        model = _loads(_unit_deck("Type647", body)).models.iloc[1]
        assert [float(i) for i in model.inputs.values()] == [20, 1000, 0.5, 0.5]

    def test_input_question(self):
        """The inputs of a printer are all connected, none to the question."""
        printer = _parse_deck().models.iloc[15]
        assert printer.inputs.size == 2
        assert [i.predecessor.one_based_idx for i in printer.inputs.values()] == [3, 6]

    def test_question_shared_between_roles(self):
        """Type24 asks one question for its inputs and its outputs."""
        integrator = "\n".join(
            [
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
        deck = _loads(_unit_deck("TYPE24", integrator, ("Type647", flow_diverter)))
        assert deck.models.iloc[1].inputs.size == 3
        assert [float(i) for i in deck.models.iloc[1].inputs.values()][:3] == [1, 2, 3]
        assert deck.models.iloc[2].inputs[0].predecessor.one_based_idx == 3

    @pytest.mark.parametrize(
        ("flags", "n_inputs", "conflict"),
        [([0, 1, 0], 2, True), ([1], 3, True), ([0, 1, 0], 3, False)],
    )
    def test_question_shared_by_parameters_and_inputs(
        self, tmp_path, caplog, flags, n_inputs, conflict
    ):
        """Parameters and inputs both keep every value, even if they disagree."""
        question = "How many inputs should be integrated?"
        cycle = (
            "<cycle><role>parameter</role><firstRow>1</firstRow><lastRow>2</lastRow>"
            "<cycles><cycle><role>parameter</role><firstRow>2</firstRow>"
            f"<lastRow>2</lastRow><cycles/><question>{question}</question>"
            "<minSize>1</minSize><maxSize>100</maxSize></cycle></cycles>"
            "<minSize>1</minSize><maxSize>50</maxSize></cycle>"
        )
        xml = Path(INPUT_FILES, "TYPE24.xml").read_text(encoding="utf-8")
        assert "</variables><cycles>" in xml
        (tmp_path / "Type24.xml").write_text(
            xml.replace("</variables><cycles>", f"</variables><cycles>{cycle}"),
            encoding="utf-8",
        )
        parameters = [24, *flags]
        initial_values = list(range(1, n_inputs + 1))
        body = "\n".join(
            [
                f"PARAMETERS {len(parameters)}",
                *map(str, parameters),
                f"INPUTS {n_inputs}",
                " ".join(["0,0"] * n_inputs),
                " ".join(map(str, initial_values)),
            ]
        )
        with caplog.at_level(logging.WARNING):
            deck = Deck.loads(_unit_deck("Type24", body), proforma_root=tmp_path)

        model = deck.models.iloc[1]
        assert _parameter_values(model) == parameters
        inputs = [i for i in model.inputs.data.values() if not i._is_question]
        assert [float(i) for i in inputs] == initial_values
        outputs = [o for o in model.outputs.data.values() if not o._is_question]
        assert len(outputs) == max(len(flags), n_inputs)
        if conflict:
            assert (
                f'Unit 1: the deck implies different answers to "{question}": '
                f"{len(flags)} from its {len(parameters)} parameters and "
                f"{n_inputs} from its {n_inputs} inputs"
            ) in caplog.text
        else:
            assert not caplog.records

    def test_inputs_and_initial_values_on_one_line(self):
        """Initial values don't add inputs to a printer."""
        pump = "\n".join(["PARAMETERS 1", "2"])
        printer = "INPUTS 2\n1,1 1,2 3 4"
        text = str(_loads(_unit_deck("Type647", pump, ("Type25c", printer))))
        saved = parse(text).units[1].inputs
        assert [c.raw for c in saved.connections] == ["1,1", "1,2"]

    def test_question_with_parameter_sized_cycle_warns(self, tmp_path, caplog):
        """The size of the question can't be told apart from the other cycle."""
        cycle = (
            "<cycle><role>parameter</role><firstRow>1</firstRow><lastRow>10</lastRow>"
            "<cycles><cycle><role>parameter</role><firstRow>10</firstRow>"
            "<lastRow>10</lastRow><cycles/><question>How many modes?</question>"
            "<minSize>1</minSize><maxSize>100</maxSize></cycle></cycles>"
            "<minSize>1</minSize><maxSize>50</maxSize></cycle>"
        )
        xml = Path(INPUT_FILES, "Type9c.xml").read_text(encoding="utf-8")
        head, _, tail = xml.rpartition("</cycles>")
        (tmp_path / "Type9c.xml").write_text(
            f"{head}{cycle}</cycles>{tail}", encoding="utf-8"
        )
        body = "PARAMETERS 14\n5 0 2 1 1 1 0 1 1 1 0 1 30 -1"
        with caplog.at_level(logging.WARNING):
            Deck.loads(_unit_deck("Type9c", body), proforma_root=tmp_path)
        assert 'Unit 1: can\'t infer the answer to "How many modes?"' in caplog.text

    @pytest.mark.parametrize("keyword", ["PARAMETERS", "INPUTS"])
    def test_cycles_are_not_resolved_for_each_value(self, monkeypatch, keyword):
        """The number of cycle resolutions doesn't grow with the deck's values."""
        n_calls = 0
        resolve_cycles = TrnsysModel._resolve_cycles

        def spy(*args):
            nonlocal n_calls
            n_calls += 1
            return resolve_cycles(*args)

        monkeypatch.setattr(TrnsysModel, "_resolve_cycles", spy)

        def count_calls(n_values):
            nonlocal n_calls
            n_calls = 0
            if keyword == "PARAMETERS":
                deck = _loads(_type14(["1"] * n_values))
            else:
                body = [f"INPUTS {n_values}", *["0,0"] * n_values, *["1"] * n_values]
                deck = _loads(_unit_deck("Type25c", "\n".join(body)))
            model = deck.models.iloc[1]
            assert getattr(model, keyword.lower()).size == n_values
            return n_calls

        assert count_calls(100) == count_calls(10)

    @pytest.mark.parametrize("last_row", [1, 2])
    def test_empty_cycle_rows(self, tmp_path, last_row):
        """A cycle whose lastRow is before its firstRow repeats nothing."""
        xml = Path(INPUT_FILES, "Type14h.xml").read_text(encoding="utf-8")
        first, sep, second = xml.partition("<firstRow>3</firstRow>")
        assert sep
        second = second.replace(
            "<lastRow>4</lastRow>", f"<lastRow>{last_row}</lastRow>", 1
        )
        (tmp_path / "Type14h.xml").write_text(first + sep + second, encoding="utf-8")
        deck = Deck.loads(_type14(["0", "1", "2", "3"]), proforma_root=tmp_path)
        assert _parameter_values(deck.models.iloc[1]) == [0, 1, 2, 3]

    def test_type4_keeps_heater_settings(self):
        """The parameters after the node heights are not shifted."""
        tank = ["1", "0.5", "4.19", "1000", "3"]
        heights = ["0.1", "0.2", "0.3", "0.4", "0.5", "0.6"]
        heater = ["2", "1", "3", "60", "4", "9000", "5", "6", "65", "7", "8000"]
        values = [*tank, *heights, *heater, "0", "21", "99"]
        body = "\n".join([f"PARAMETERS {len(values)}", *values])
        model = _loads(_unit_deck("Type4a", body)).models.iloc[1]
        assert _parameter_values(model) == [float(v) for v in values]
        assert float(model.parameters["Height_of_node_6"]) == 0.6
        assert float(model.parameters["Set_point_temperature_for_element_1"]) == 60
        assert float(model.parameters["Maximum_heating_rate_of_element_2"]) == 8000

    def test_rows_sized_by_a_parameter(self):
        """Type9c stores the settings of each value to read together."""
        values = [5, 0, 3, 1, 1, 11, 12, 1, 0, 21, 22, 0, 1, 31, 32, 1, 30, -1]
        body = "\n".join([f"PARAMETERS {len(values)}", *map(str, values)])
        model = _loads(_unit_deck("Type9c", body)).models.iloc[1]
        assert _parameter_values(model) == values
        for n in (1, 2, 3):
            assert float(model.parameters[f"Multiplication_factor_{n}"]) == 10 * n + 1
            assert float(model.parameters[f"Addition_factor_{n}"]) == 10 * n + 2
