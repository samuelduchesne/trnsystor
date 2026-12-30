"""Tests for the new parsing infrastructure (lexer + parser)."""

from pathlib import Path

import pytest

from trnsystor.parsing.lexer import TokenKind, tokenize
from trnsystor.parsing.parser import parse

DCK_FILE = Path("tests/input_files/test_deck.dck")


class TestLexer:
    def test_tokenize_version(self):
        tokens = tokenize("VERSION 18")
        assert tokens[0].kind == TokenKind.VERSION
        assert tokens[0].payload == "18"

    def test_tokenize_simulation(self):
        tokens = tokenize("SIMULATION \t START\t STOP\t STEP\t! comment")
        t = next(t for t in tokens if t.kind == TokenKind.SIMULATION)
        assert "START" in t.payload

    def test_tokenize_unit(self):
        tokens = tokenize("UNIT 2 TYPE 50\t PV/T")
        t = next(t for t in tokens if t.kind == TokenKind.UNIT)
        assert "2" in t.payload
        assert "50" in t.payload

    def test_tokenize_studio_markup(self):
        tokens = tokenize("*$UNIT_NAME PV/T")
        assert tokens[0].kind == TokenKind.STUDIO_UNIT_NAME
        assert tokens[0].payload == "PV/T"

    def test_tokenize_studio_position(self):
        tokens = tokenize("*$POSITION 207 182")
        assert tokens[0].kind == TokenKind.STUDIO_POSITION
        assert tokens[0].payload == "207 182"

    def test_tokenize_comment_lines(self):
        for line in [
            "* This is a comment",
            "*** stars comment",
            "! exclamation comment",
            "*$# hash comment",
        ]:
            tokens = tokenize(line)
            assert tokens[0].kind == TokenKind.COMMENT, f"Failed for: {line}"

    def test_tokenize_link(self):
        tokens = tokenize("*!LINK 26:17")
        assert tokens[0].kind == TokenKind.LINK
        assert "26:17" in tokens[0].payload

    def test_tokenize_connection_set(self):
        tokens = tokenize("*!CONNECTION_SET 0:20:40:20:3:12632256:2:0:1:490,324")
        assert tokens[0].kind == TokenKind.LINK_CONNECTION_SET

    def test_tokenize_link_style_markers(self):
        tokens = tokenize("*!LINK_STYLE\n*!LINK_STYLE_END")
        kinds = [t.kind for t in tokens]
        assert TokenKind.LINK_STYLE in kinds
        assert TokenKind.LINK_STYLE_END in kinds

    def test_tokenize_data_line(self):
        tokens = tokenize("4.19\t\t! 4 Fluid Thermal Capacitance")
        assert tokens[0].kind == TokenKind.DATA_LINE
        assert "4.19" in tokens[0].payload

    def test_tokenize_blank_line(self):
        tokens = tokenize("\n")
        blanks = [t for t in tokens if t.kind == TokenKind.BLANK]
        assert len(blanks) > 0

    def test_tokenize_end(self):
        tokens = tokenize("END")
        assert tokens[0].kind == TokenKind.END

    def test_tokenize_assign(self):
        line = 'ASSIGN "C:\\path\\to\\file.tm2" 30'
        tokens = tokenize(line)
        assert tokens[0].kind == TokenKind.ASSIGN

    def test_tokenize_constants(self):
        tokens = tokenize("CONSTANTS 3")
        assert tokens[0].kind == TokenKind.CONSTANTS
        assert tokens[0].payload == "3"

    def test_tokenize_user_constants(self):
        text = "*$USER_CONSTANTS\nEQUATIONS 1\n*$USER_CONSTANTS_END"
        tokens = tokenize(text)
        kinds = [t.kind for t in tokens]
        assert TokenKind.USER_CONSTANTS in kinds
        assert TokenKind.USER_CONSTANTS_END in kinds

    def test_tokenize_case_insensitive(self):
        for line in ["version 18", "VERSION 18", "Version 18"]:
            tokens = tokenize(line)
            assert tokens[0].kind == TokenKind.VERSION

    def test_tokenize_full_deck(self):
        text = DCK_FILE.read_text()
        tokens = tokenize(text)
        kinds = {t.kind for t in tokens}
        assert TokenKind.VERSION in kinds
        assert TokenKind.UNIT in kinds
        assert TokenKind.PARAMETERS in kinds
        assert TokenKind.INPUTS in kinds
        assert TokenKind.END in kinds
        assert TokenKind.LINK in kinds

    def test_line_numbers_preserved(self):
        text = "VERSION 18\n\nUNIT 2 TYPE 50 PV/T"
        tokens = tokenize(text)
        version = next(t for t in tokens if t.kind == TokenKind.VERSION)
        unit = next(t for t in tokens if t.kind == TokenKind.UNIT)
        assert version.line_number == 1
        assert unit.line_number == 3


class TestParser:
    def test_parse_version(self):
        deck = parse("VERSION 18")
        assert deck.version is not None
        assert deck.version.version == "18"

    def test_parse_simulation(self):
        text = "SIMULATION START STOP STEP"
        deck = parse(text)
        assert deck.simulation is not None
        assert deck.simulation.start == "START"
        assert deck.simulation.stop == "STOP"
        assert deck.simulation.step == "STEP"

    def test_parse_tolerances(self):
        deck = parse("TOLERANCES 0.001 0.001")
        assert deck.tolerances is not None
        assert deck.tolerances.integration == 0.001

    def test_parse_limits(self):
        deck = parse("LIMITS 30 500 50")
        assert deck.limits is not None
        assert deck.limits.max_iterations == 30
        assert deck.limits.max_warnings == 500
        assert deck.limits.trace_limit == 50

    def test_parse_generic_statements(self):
        text = "DFQ 1\nWIDTH 80\nSOLVER 0 1 1\nNAN_CHECK 0"
        deck = parse(text)
        keywords = [s.keyword for s in deck.statements]
        assert "dfq" in keywords
        assert "width" in keywords
        assert "solver" in keywords
        assert "nan_check" in keywords

    def test_parse_constants_block(self):
        text = "CONSTANTS 3\nSTART=2880\nSTOP=3048\nSTEP=0.25"
        deck = parse(text)
        assert len(deck.constants_blocks) == 1
        block = deck.constants_blocks[0]
        assert len(block.constants) == 3
        assert block.constants[0].name == "START"
        assert block.constants[0].expression == "2880"

    def test_parse_equations_block(self):
        text = "EQUATIONS 1\nnPlots = (STOP-START)/168."
        deck = parse(text)
        assert len(deck.equation_blocks) == 1
        block = deck.equation_blocks[0]
        assert len(block.equations) == 1
        assert block.equations[0].name == "nPlots"
        assert "(STOP-START)/168." in block.equations[0].expression

    def test_parse_user_constants_block(self):
        text = (
            "*$USER_CONSTANTS\n"
            "EQUATIONS 1\n"
            "nPlots = (STOP-START)/168.\n"
            "*$USER_CONSTANTS_END"
        )
        deck = parse(text)
        assert len(deck.user_constants_blocks) == 1
        uc = deck.user_constants_blocks[0]
        assert uc.equations_block is not None
        assert len(uc.equations_block.equations) == 1

    def test_parse_unit_block(self):
        text = (
            "UNIT 2 TYPE 50\t PV/T\n"
            "*$UNIT_NAME PV/T\n"
            "*$MODEL .\\Type50d.tmf\n"
            "*$POSITION 207 182\n"
            "*$LAYER Main #\n"
            "PARAMETERS 3\n"
            "4\t\t! 1 Mode\n"
            "12\t\t! 2 Area\n"
            "0.7\t\t! 3 Efficiency\n"
            "INPUTS 2\n"
            "21,1 \t\t! connection\n"
            "0,0\t\t! unconnected\n"
            "*** INITIAL INPUT VALUES\n"
            "0 0.2\n"
        )
        deck = parse(text)
        assert len(deck.units) == 1
        ub = deck.units[0]
        assert ub.unit.unit_number == 2
        assert ub.unit.type_number == 50
        assert ub.unit.name == "PV/T"
        assert ub.parameters is not None
        assert len(ub.parameters.values) == 3
        assert ub.parameters.values[0] == "4"
        assert ub.inputs is not None
        assert len(ub.inputs.connections) == 2
        assert ub.inputs.connections[0].raw == "21,1"
        assert ub.inputs.connections[1].raw == "0,0"
        assert len(ub.inputs.initial_values) == 2

    @pytest.mark.parametrize(
        ("lines", "connections", "initial_values"),
        [
            (["INPUTS 2", "1,1 1,2 T1 T2"], ["1,1", "1,2"], ["T1", "T2"]),
            (
                ["INPUTS 4", "1,1 1,2 1,1", "1,2 a b", "c d"],
                ["1,1", "1,2", "1,1", "1,2"],
                ["a", "b", "c", "d"],
            ),
            (["INPUTS 2", "1,1", "1,2", "3 4"], ["1,1", "1,2"], ["3", "4"]),
        ],
    )
    def test_parse_inputs_stops_at_count(self, lines, connections, initial_values):
        """Tokens past the declared count are initial values (issue #25)."""
        (unit,) = parse("\n".join(["UNIT 1 TYPE 25 Printer", *lines, "END"])).units
        assert [c.raw for c in unit.inputs.connections] == connections
        assert list(unit.inputs.initial_values) == initial_values

    @pytest.mark.parametrize("card", ["INPUTS", "INPUTS 0"])
    def test_parse_inputs_without_count(self, card, caplog):
        """The first line holds the connections if their number is not declared."""
        text = f"UNIT 1 TYPE 25 P\n{card}\n1,1 1,2\n3 4\nEND"
        (unit,) = parse(text).units
        assert [c.raw for c in unit.inputs.connections] == ["1,1", "1,2"]
        assert unit.inputs.initial_values == ("3", "4")
        assert "Line 3: the INPUTS card of unit 1 has no count" in caplog.text

    def test_parse_no_inputs(self, caplog):
        """A unit can declare that it has no inputs."""
        (unit,) = parse("UNIT 1 TYPE 25 P\nINPUTS 0\nEND").units
        assert unit.inputs.connections == ()
        assert not caplog.records

    def test_parse_parameters_stops_at_count(self):
        """Tokens past the declared count are not parameters."""
        text = "UNIT 1 TYPE 14 Load\nPARAMETERS 4\n0 1 2\n3 4 5\nEND"
        (unit,) = parse(text).units
        assert unit.parameters.values == ("0", "1", "2", "3")

    def test_parse_derivatives(self):
        text = (
            "UNIT 14 TYPE 47\t battery bank\n"
            "PARAMETERS 1\n"
            "1\n"
            "INPUTS 1\n"
            "7,2\n"
            "*** INITIAL INPUT VALUES\n"
            "0\n"
            "DERIVATIVES 1\n"
            "20\t\t! 1 State of charge1\n"
        )
        deck = parse(text)
        assert len(deck.units) == 1
        assert deck.units[0].derivatives is not None
        assert deck.units[0].derivatives.values == ("20",)

    def test_parse_external_files(self):
        text = (
            "UNIT 4 TYPE 15\t Boulder, CO\n"
            "PARAMETERS 1\n"
            "2\n"
            "*** External files\n"
            'ASSIGN "C:\\path\\file.tm2" 30\n'
        )
        deck = parse(text)
        assert len(deck.units) == 1
        assert len(deck.units[0].external_files) == 1
        ef = deck.units[0].external_files[0]
        assert ef.path == "C:\\path\\file.tm2"
        assert ef.logical_unit == 30

    def test_parse_labels(self):
        text = (
            "UNIT 3 TYPE 65\t LIQUID SIDE\n"
            "PARAMETERS 1\n"
            "5\n"
            "INPUTS 1\n"
            "4,1\n"
            "*** INITIAL INPUT VALUES\n"
            "T_ambDB\n"
            "LABELS  3\n"
            '"Temperature [C]"\n'
            '"Flow Rate [kg/h]"\n'
            '"liquid loop"\n'
        )
        deck = parse(text)
        assert deck.units[0].labels is not None
        assert deck.units[0].labels.count == 3
        assert len(deck.units[0].labels.values) == 3

    def test_parse_link_styles(self):
        text = (
            "*!LINK_STYLE\n"
            "*!LINK 26:17\n"
            "*!CONNECTION_SET 0:20:40:20:3:12632256:2:0:1:490,324\n"
            "*!LINK 16:26\n"
            "*!CONNECTION_SET 0:40:40:20:2:12632256:2:0:1:645,216\n"
            "*!LINK_STYLE_END\n"
        )
        deck = parse(text)
        assert len(deck.links) == 2
        assert deck.links[0].u == 26
        assert deck.links[0].v == 17
        assert deck.links[1].u == 16
        assert deck.links[1].v == 26

    def test_parse_equation_block_with_studio(self):
        text = (
            "EQUATIONS 1\n"
            "pLoad = 500.*3.6*[12,1]\n"
            "*$UNIT_NAME pLoad\n"
            "*$LAYER Main\n"
            "*$POSITION 573 602\n"
            "*$UNIT_NUMBER 13\n"
        )
        deck = parse(text)
        assert len(deck.equation_blocks) == 1
        eq = deck.equation_blocks[0]
        assert eq.equations[0].name == "pLoad"

    def test_parse_full_deck(self):
        text = DCK_FILE.read_text()
        deck = parse(text)

        # Version
        assert deck.version is not None
        assert deck.version.version == "18"

        # Control cards
        assert deck.simulation is not None
        assert deck.tolerances is not None
        assert deck.limits is not None
        assert len(deck.statements) > 0

        # Constants
        assert len(deck.constants_blocks) >= 1
        total_constants = sum(len(b.constants) for b in deck.constants_blocks)
        assert total_constants == 3  # START, STOP, STEP

        # User constants (equation block)
        assert len(deck.user_constants_blocks) >= 1

        # Units (TrnsysModel components)
        assert len(deck.units) >= 15

        # Check a specific unit
        unit2 = next(u for u in deck.units if u.unit.unit_number == 2)
        assert unit2.unit.type_number == 50
        assert unit2.unit.name == "PV/T"
        assert unit2.parameters is not None
        assert len(unit2.parameters.values) == 13
        assert unit2.inputs is not None
        assert len(unit2.inputs.connections) == 8

        # Equation blocks (pLoad, flow control)
        assert len(deck.equation_blocks) >= 2

        # Links
        assert len(deck.links) > 0

    def test_parse_multiple_units(self):
        text = DCK_FILE.read_text()
        deck = parse(text)
        unit_numbers = [u.unit.unit_number for u in deck.units]
        # Check that we got all expected units from the test deck
        expected_units = [
            2,
            3,
            4,
            5,
            7,
            9,
            10,
            11,
            12,
            14,
            15,
            16,
            17,
            18,
            21,
            23,
            24,
            25,
            26,
        ]
        for expected in expected_units:
            assert expected in unit_numbers, f"Unit {expected} not found"


class TestRoundTrip:
    def test_implicit_parameter_cycle(self, caplog):
        """Type14h stores time/value pairs without a separate point count."""
        from trnsystor.deck import Deck

        text = (
            "UNIT 9 TYPE 14 Load profile\n"
            "*$MODEL .\\Type14h.tmf\n"
            "PARAMETERS 8\n"
            "0 0\n"
            "7 0\n"
            "7 0.2\n"
            "9 0.3\n"
            "END\n"
        )
        deck = Deck.loads(text, proforma_root="tests/input_files")
        assert "Unit 9: " not in caplog.text
        model = next(iter(deck.models))
        params = model.parameters
        assert params.size == 8
        assert float(params["Time_at_point_2"]) == 7
        assert float(params["Value_at_point_2"]) == 0.2
        assert float(params["Time_at_point_3"]) == 9
        assert float(params["Value_at_point_3"]) == 0.3

        params["Value_at_point_2"] = 0.5
        serialized = str(deck)
        block = parse(serialized).units[0].parameters
        assert block is not None
        assert list(map(float, block.values)) == [0, 0, 7, 0, 7, 0.5, 9, 0.3]

    def test_implicit_cycle_before_fixed_parameters(self):
        """Type4a has one height per node followed by fixed heater settings."""
        from trnsystor.deck import Deck

        text = (
            "UNIT 2 TYPE 4 Tank\n"
            "*$MODEL .\\Type4a.tmf\n"
            "PARAMETERS 22\n"
            "1 0.35 4.19 1000 3\n"
            "0.15 0.2 0.3\n"
            "1 1 1 55 5 16200 1 1 55 5 16200 0 20 99\n"
            "END\n"
        )
        deck = Deck.loads(text, proforma_root="tests/input_files")
        params = next(iter(deck.models)).parameters
        assert params.size == 22
        assert float(params["Height_of_node_3"]) == 0.3
        assert float(params["Auxiliary_heater_mode"]) == 1
        assert float(params["Boiling_point"]) == 99

    @pytest.mark.parametrize(
        ("count", "size", "warning"),
        [
            (5, 6, "the deck has 5 parameters but Type14 has 6"),
            (9, 10, "the deck has 9 parameters but Type14 has 10"),
            (204, 204, "outside of the proforma's range [1, 100]"),
        ],
    )
    def test_excess_profile_values(self, count, size, warning, caplog):
        """Keep every value of incomplete or oversized cycles, with a warning."""
        # The deck wins over the proforma: no value is dropped to fit complete
        # points or the XML limit. The last point is completed with its default.
        from trnsystor.deck import Deck

        values = list(range(count))
        text = (
            "UNIT 9 TYPE 14 Load profile\n"
            "*$MODEL .\\Type14h.tmf\n"
            f"PARAMETERS {count}\n"
            f"{' '.join(map(str, values))}\n"
            "END\n"
        )
        deck = Deck.loads(text, proforma_root="tests/input_files")
        block = parse(str(deck)).units[0].parameters
        assert block is not None
        assert list(map(float, block.values)) == values + [0] * (size - count)
        assert "Unit 9: " in caplog.text
        assert warning in caplog.text

    def test_empty_parameter_cycle(self, tmp_path):
        """A reversed XML row range leaves the original parameters in place."""
        from trnsystor.deck import Deck

        xml = Path("tests/input_files/Type14h.xml").read_text(encoding="utf-8")
        (tmp_path / "Type14h.xml").write_text(
            xml.replace("<firstRow>3</firstRow>", "<firstRow>5</firstRow>"),
            encoding="utf-8",
        )
        text = (
            "UNIT 9 TYPE 14 Load profile\n"
            "*$MODEL .\\Type14h.tmf\n"
            "PARAMETERS 4\n0 0 7 0.2\nEND\n"
        )
        deck = Deck.loads(text, proforma_root=tmp_path)
        params = next(iter(deck.models)).parameters
        assert params.size == 4
        assert float(params["Value_at_point"]) == 0.2

    def test_excess_nodes_preserve_heater_settings(self, caplog):
        """Keep the 101st height as well as every fixed tank setting."""
        from trnsystor.deck import Deck

        # The deck wins over the proforma: the height past the XML limit of 100
        # nodes is not dropped, and doesn't shift the settings that follow.
        prefix = [1, 0.35, 4.19, 1000, 3]
        heights = [0.2] * 100
        settings = [1, 1, 1, 55, 5, 16200, 1, 1, 55, 5, 16200, 0, 20, 99]
        values = prefix + heights + [0.3] + settings
        text = (
            "UNIT 2 TYPE 4 Tank\n"
            "*$MODEL .\\Type4a.tmf\n"
            f"PARAMETERS {len(values)}\n"
            f"{' '.join(map(str, values))}\n"
            "END\n"
        )
        deck = Deck.loads(text, proforma_root="tests/input_files")
        block = parse(str(deck)).units[0].parameters
        assert block is not None
        assert list(map(float, block.values)) == values
        assert "outside of the proforma's range [1, 100]" in caplog.text

    def test_serialize_is_idempotent(self):
        """Calling str(deck) twice produces the same output."""
        from trnsystor.deck import Deck

        dck = Deck.read_file(DCK_FILE, proforma_root="tests/input_files")
        first = str(dck)
        second = str(dck)
        assert first == second

    def test_roundtrip_preserves_structure(self):
        """Parse → serialize → re-parse produces the same component set."""
        from trnsystor.deck import Deck

        dck1 = Deck.read_file(DCK_FILE, proforma_root="tests/input_files")
        text1 = str(dck1)

        dck2 = Deck.loads(text1, proforma_root="tests/input_files")

        # Same number of models
        assert len(dck1.models) == len(dck2.models)

        # Same unit numbers
        units1 = sorted(m.unit_number for m in dck1.models)
        units2 = sorted(m.unit_number for m in dck2.models)
        assert units1 == units2

        # Same model types
        types1 = sorted(type(m).__name__ for m in dck1.models)
        types2 = sorted(type(m).__name__ for m in dck2.models)
        assert types1 == types2


class TestKeywordNamedEntries:
    """Entries of a block that start with a keyword are not control cards (#198)."""

    def test_assignments_named_like_keywords(self):
        deck = parse(
            "VERSION 18\nCONSTANTS 3\nSTART = 0\nEND = 8760\nSTEP = 1\n"
            "EQUATIONS 2\nWIDTH = 10\nAREA = WIDTH * 2\nEND\n"
        )

        (constants,) = deck.constants_blocks
        (equations,) = deck.equation_blocks
        assert [(c.name, c.expression) for c in constants.constants] == [
            ("START", "0"),
            ("END", "8760"),
            ("STEP", "1"),
        ]
        assert [(e.name, e.expression) for e in equations.equations] == [
            ("WIDTH", "10"),
            ("AREA", "WIDTH * 2"),
        ]
        assert deck.statements == []

    @pytest.mark.parametrize("line", ["End = 1", "LIST =2", "map\t= 3 ! comment"])
    def test_assignment_is_a_data_line(self, line):
        (token,) = tokenize(line)
        assert token.kind is TokenKind.DATA_LINE

    @pytest.mark.parametrize("line", ["END", "WIDTH 120", "UNIT 3 TYPE 2 Name"])
    def test_control_cards_are_still_keywords(self, line):
        (token,) = tokenize(line)
        assert token.kind is not TokenKind.DATA_LINE

    def test_labels_starting_with_a_keyword(self):
        deck = parse(
            "UNIT 1 TYPE 65 Plotter\nLABELS 5\nTemperatures\nEnd time\n"
            "Unit 2 flow\nMap of zones\nVersion\nEND\n"
        )

        assert deck.units[0].labels.values == (
            "Temperatures",
            "End time",
            "Unit 2 flow",
            "Map of zones",
            "Version",
        )
        assert len(deck.units) == 1

    def test_label_keeps_its_case_and_loses_its_comment(self):
        deck = parse("UNIT 1 TYPE 65 Plotter\nLABELS 1\n  End Time ! of the run\nEND\n")

        assert deck.units[0].labels.values == ("End Time",)

    @pytest.mark.parametrize(
        "card",
        [
            "UNIT 2 TYPE 3 Pump",
            "UNIT 2 3 Pump",
            "END",
            "EQUATIONS 1\nx = 1",
            "PARAMETERS 1\n5",
        ],
    )
    def test_too_few_labels_do_not_swallow_the_next_card(self, card):
        deck = parse(f"UNIT 1 TYPE 65 Plotter\nLABELS 3\nTemperatures\n{card}\nEND\n")

        assert deck.units[0].labels.values == ("Temperatures",)
        if card.startswith("UNIT"):
            assert [u.unit.unit_number for u in deck.units] == [1, 2]
        if card.startswith("EQUATIONS"):
            assert len(deck.equation_blocks) == 1
        if card.startswith("PARAMETERS"):
            assert deck.units[0].parameters.values == ("5",)

    def test_parameters_named_like_keywords(self):
        deck = parse(
            "CONSTANTS 2\nWIDTH = 3\nLIMITS = 4\n"
            "UNIT 1 TYPE 2 Pump\nPARAMETERS 3\nWIDTH\nLIMITS\n7\n"
            "INPUTS 2\nVERSION\n0,0\n1 2\nEND\n"
        )

        (unit,) = deck.units
        assert unit.parameters.values == ("WIDTH", "LIMITS", "7")
        assert [c.raw for c in unit.inputs.connections] == ["VERSION", "0,0"]
        assert unit.inputs.initial_values == ("1", "2")
        assert deck.statements == []

    @pytest.mark.parametrize("name", ["END", "LIST", "NOLIST", "MAP"])
    def test_bare_card_names_still_end_a_block(self, name):
        """A card that takes no argument can't be told from a name: it stays a card."""
        deck = parse(f"UNIT 1 TYPE 2 Pump\nPARAMETERS 2\n1\n{name}\n")

        assert deck.units[0].parameters.values == ("1",)

    def test_unit_card_without_type_after_too_few_parameters(self):
        deck = parse("UNIT 1 TYPE 2 Pump\nPARAMETERS 3\n1 2\nUNIT 2 50 Fan\nEND\n")

        assert [u.unit.unit_number for u in deck.units] == [1, 2]
        assert deck.units[0].parameters.values == ("1", "2")

    @pytest.mark.parametrize("block", ["LABELS", "LABELS 0", "PARAMETERS 0"])
    def test_block_without_entries_takes_none(self, block):
        deck = parse(f"UNIT 1 TYPE 2 Pump\n{block}\nWIDTH\nEND\n")

        (unit,) = deck.units
        assert not (unit.labels and unit.labels.values)
        assert not (unit.parameters and unit.parameters.values)

    def test_card_after_too_few_parameters(self):
        deck = parse("UNIT 1 TYPE 2 Pump\nPARAMETERS 3\n1 2\nINPUTS 1\n0,0\n5\nEND\n")

        (unit,) = deck.units
        assert unit.parameters.values == ("1", "2")
        assert len(unit.inputs.connections) == 1
