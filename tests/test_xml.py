"""Test module."""

import copy
import itertools
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile

import pytest
from shapely.geometry import LineString, Point

from trnsystor.component import Component
from trnsystor.context import DeckContext
from trnsystor.parsing.parser import parse
from trnsystor.statement import Constant, Equation
from trnsystor.trnsysmodel import TrnsysModel


@pytest.fixture
def fan_type():
    """Fixture to create a TrnsysModel from xml."""
    from trnsystor.trnsysmodel import TrnsysModel

    fan1 = TrnsysModel.from_xml(Path("tests/input_files/Type146.xml"))
    return fan1


@pytest.fixture
def pipe_type():
    """Fixture to create a TrnsysModel from xml. Also tests using a Path."""
    from trnsystor.trnsysmodel import TrnsysModel

    pipe = TrnsysModel.from_xml("tests/input_files/Type951.xml")
    return pipe


@pytest.fixture
def tank_type():
    from trnsystor.trnsysmodel import TrnsysModel

    return TrnsysModel.from_xml("tests/input_files/Type4a.xml")


@pytest.fixture
def plotter():
    plot = TrnsysModel.from_xml("tests/input_files/Type65d.xml")
    return plot


@pytest.fixture(scope="class")
def weather_type():
    from trnsystor.trnsysmodel import TrnsysModel

    return TrnsysModel.from_xml("tests/input_files/Type15-3.xml")


class TestTrnsysModel:
    def test_chiller_type(self):
        """Test loading a proforma with unknown tags (logs a warning)."""
        from trnsystor.trnsysmodel import TrnsysModel

        fan1 = TrnsysModel.from_xml("tests/input_files/Type107-simplified.xml")
        assert fan1 is not None

    def test_unit_name(self, pipe_type):
        assert pipe_type.unit_name == "Type951"

    def test_cycles(self, pipe_type):
        n_nodes = 20
        pipe_type.parameters["Number_of_Radial_Soil_Nodes"] = n_nodes

        mylist = list(pipe_type.parameters.keys())
        sub = "Radial_Distance_of_Node_"
        actual = len([s for s in mylist if sub.lower() in s.lower()])

        assert pipe_type.parameters["Radial_Distance_of_Node_1"].idx == 27
        assert pipe_type.parameters["Radial_Distance_of_Node_1"].one_based_idx == 28
        assert actual == n_nodes

    def test_cycles_2(self, pipe_type):
        """changing number of fluid nodes from 100 to 20 should create 20 outputs.

        for pipe 2 and 20 outputs for pipe 1
        """
        outputs = pipe_type.outputs
        mylist = list(outputs.keys())
        sub_1 = "Average_Fluid_Temperature_Pipe_1_"
        sub_2 = "Average_Fluid_Temperature_Pipe_2_"
        expected_1 = len([s for s in mylist if sub_1.lower() in s.lower()])
        expected_2 = len([s for s in mylist if sub_2.lower() in s.lower()])

        assert expected_1 == 100
        assert expected_2 == 100

        n_nodes = 20
        pipe_type.parameters["Number_of_Fluid_Nodes"] = n_nodes

        outputs = pipe_type.outputs
        mylist = list(outputs.keys())
        sub_1 = "Average_Fluid_Temperature_Pipe_1_"
        sub_2 = "Average_Fluid_Temperature_Pipe_2_"
        expected_1 = len([s for s in mylist if sub_1.lower() in s.lower()])
        expected_2 = len([s for s in mylist if sub_2.lower() in s.lower()])

        assert n_nodes == expected_1
        assert n_nodes == expected_2

    def test_cycles_issue14(self):
        """https://github.com/samuelduchesne/trnsystor/issues/14."""
        from trnsystor.trnsysmodel import TrnsysModel

        valve = TrnsysModel.from_xml("tests/input_files/Type647.xml")
        assert valve.parameters["Number_of_Outlet_Ports"].value == 2
        assert valve.outputs["Outlet_Flowrate_1"]
        assert valve.outputs["Outlet_Flowrate_2"]
        with pytest.raises(KeyError):
            # Make sure the cyclebase is not returned
            assert valve.outputs["Outlet_Flowrate"]

    def test_cycles_order(self):
        from trnsystor.trnsysmodel import TrnsysModel

        weather_type = TrnsysModel.from_xml("tests/input_files/Type15-3.xml")

        assert weather_type.outputs[24].name == "Beam radiation for surface-1"

        weather_type.parameters["Number_of_surfaces"] = 2

        assert weather_type.outputs[26].name == "Beam radiation for surface-2"

    def test_cycles_interleave_rows(self):
        """Rows of the same cycle repeat together (issue #25)."""
        model = TrnsysModel.from_xml("tests/input_files/Type14h.xml")
        question = next(k for k, v in model.parameters.data.items() if v._is_question)
        model.parameters[question] = 3

        names = [p.name for p in model.parameters.values() if not p._is_question]
        assert names == [
            "Initial value of time",
            "Initial value of function",
            "Time at point-1",
            "Value at point-1",
            "Time at point-2",
            "Value at point-2",
            "Time at point-3",
            "Value at point-3",
        ]
        assert str(model.parameters).startswith("PARAMETERS 8\n")

    def test_cycles_do_not_overlap_next_rows(self, tank_type):
        """Variables that follow a cycle stay after its last repetition."""
        tank_type.parameters[
            "How_many_temperature_levels_nodes_should_be_used_in_the_tank_"
        ] = 3
        assert [p.name for p in tank_type.parameters[4:9]] == [
            "Tank loss coefficient",
            "Height of node-1",
            "Height of node-2",
            "Height of node-3",
            "Auxiliary heater mode",
        ]

    @pytest.mark.parametrize("n_nodes", [5, 15])
    def test_resize_cycle_of_copy(self, pipe_type, n_nodes):
        """The cycles of a copy can be resized, independently of the original."""
        size = pipe_type.parameters.size
        n_default = int(pipe_type.parameters["Number_of_Radial_Soil_Nodes"])
        pipe_type.parameters["Radial_Distance_of_Node_1"] = 0.5
        new = pipe_type.copy()
        new.parameters["Number_of_Radial_Soil_Nodes"] = n_nodes

        assert new.parameters.size == size - n_default + n_nodes
        assert float(new.parameters["Radial_Distance_of_Node_1"]) == 0.5
        assert all(p.model is new for p in new.parameters.values())
        assert pipe_type.parameters.size == size

    def test_unknown_tag_warns(self, tank_type, caplog):
        """Unknown tags in a proforma should log a warning, not block."""
        import logging

        from bs4 import BeautifulSoup

        from trnsystor.trnsysmodel import TrnsysModel

        with open("tests/input_files/Type4a.xml") as xml:
            soup = BeautifulSoup(xml, "xml")
            new_tag = soup.new_tag("obscureTag")
            new_tag.string = "this is a test"
            soup.find("TrnsysModel").append(new_tag)
        with NamedTemporaryFile("w", delete=False) as tmp:
            tmp.write(str(soup))
            tmp.close()
            with caplog.at_level(logging.WARNING, logger="trnsystor.trnsysmodel"):
                model = TrnsysModel.from_xml(tmp.name)
            os.unlink(tmp.name)
        assert "obscureTag" in caplog.text
        assert model is not None

    def test_out_of_bounds(self, pipe_type):
        """Trigger ValueError because out of bounds."""
        with pytest.raises(ValueError):
            pipe_type.parameters["Number_of_Radial_Soil_Nodes"] = 21

    def test_get_attr(self, fan_type):
        """Test getter for class TypeVariable."""
        in_air_temp = fan_type.inputs["Inlet_Air_Temperature"]
        assert in_air_temp

    def test_set_attr(self, fan_type):
        """Test setter for class TypeVariable."""
        new_value = 12
        attr_name = "Inlet_Air_Temperature"
        fan_type.inputs[attr_name] = new_value

        Q_ = fan_type.inputs[attr_name].value
        assert fan_type.inputs[attr_name].value == Q_.__class__(new_value, Q_.units)

    def test_set_attr_quantity(self, fan_type):
        """Test setter for class TypeVariable with type _Quantity.

        This tests setting a value with different but equivalent units.
        """
        attr_name = "Rated_Volumetric_Flow_Rate"
        new_value = fan_type.parameters[attr_name].value.to("m^3/s") * 10
        fan_type.parameters[attr_name] = new_value

        assert fan_type.parameters[attr_name].value == new_value.to("l/s")

    def test_get_initial_input_values(self, tank_type):
        print(tank_type.initial_input_values)

    def test_set_initial_input_values(self, fan_type):
        new_value = -20
        attr_name = "Inlet_Air_Temperature"
        fan_type.initial_input_values[attr_name] = new_value
        assert fan_type.initial_input_values[attr_name]

    def test_get_attr_derivative(self, tank_type):
        """Test setter for class Derivative."""
        attr_name = "Initial_temperature_of_node_1"
        assert tank_type.derivatives[attr_name].value.m == 50.0

    def test_set_attr_derivative(self, tank_type):
        """Test setter for class Derivative."""
        attr_name = "Initial_temperature_of_node_1"
        tank_type.derivatives[attr_name] = 60
        assert tank_type.derivatives[attr_name].value.m == 60.0

    def test_get_attr_specialCards(self, plotter: TrnsysModel):
        assert plotter.special_cards
        assert plotter.special_cards[0].name == "LABELS"
        print(plotter.special_cards)

    def test_set_attr_cycle_parameters(self, pipe_type):
        """Test setter for class TypeVariable."""
        attr_name = "Radial_Distance_of_Node_1"
        new_value = 0.05
        pipe_type.parameters[attr_name] = new_value

        Q_ = pipe_type.parameters[attr_name].value
        assert pipe_type.parameters[attr_name].value == Q_.__class__(
            new_value, Q_.units
        )

    def test_to_deck(self, fan_type):
        """Test to Input File representation of a TrnsysModel."""
        print(fan_type._to_deck())

    def test_initial_input_values_slice_getter(self, fan_type):
        """Test getter using a slide."""
        assert len(fan_type.initial_input_values[0:3]) == 3

    def test_initial_input_values(self, fan_type):
        """Assert initial input values repr and modification."""
        assert (
            repr(fan_type.initial_input_values)
            == '7 Initial Input Values:\n"Inlet_Air_Temperature": 20 '
            '°C\n"Inlet_Air_Humidity_Ratio": 0.008\n'
            '"Inlet_Air_Relative_Humidity": 50 %\n"Air_Flow_Rate": 2000 kg/hr\n'
            '"Inlet_Air_Pressure": 1 atm\n"Control_Signal": 1\n'
            '"Air_Side_Pressure_Increase": 0 atm'
        )

        assert fan_type.initial_input_values[0].value.m == 20
        fan_type.initial_input_values[0] = 21
        assert fan_type.initial_input_values[0].value.m == 21

        # set using a Quantity instead of a
        Q_ = fan_type.initial_input_values[0].value
        fan_type.initial_input_values[0] = Q_.__class__(21, Q_.units)

        # set using Equation or Constant
        fan_type.initial_input_values[0] = Constant("A=21")

        # assert error when using wring type (e.g. a list)
        with pytest.raises(TypeError):
            fan_type.initial_input_values[0] = [0, 1, 2]

    def test_initial_input_values_to_deck(self, fan_type):
        """Test to Input File representation of a TrnsysModel."""
        print(fan_type.initial_input_values._to_deck())

    def test_set_attr_cycle_question(self, tank_type):
        attr_name = "Besides_the_top_and_bottom_nodes_how_many_other_nodes_are_there_"
        new_value = 10
        tank_type.outputs[attr_name] = new_value

        Q_ = tank_type.outputs[attr_name].value
        assert tank_type.outputs[attr_name].value == Q_.__class__(new_value, Q_.units)

    def test_set_attr_cycle_question_2(self, tank_type):
        attr_name = "How_many_temperature_levels_nodes_should_be_used_in_the_tank_"
        new_value = 10
        tank_type.parameters[attr_name] = new_value

        Q_ = tank_type.parameters[attr_name].value
        assert tank_type.parameters[attr_name].value == Q_.__class__(
            new_value, Q_.units
        )

    def test_derivatives_exclude_cycle_question(self, tank_type):
        """The cycle question is not counted, iterated or printed (#190)."""
        derivatives = tank_type.derivatives

        assert derivatives.size == 1
        assert [d.name for d in derivatives.values()] == [
            "Initial temperature of node-1"
        ]
        assert derivatives[0].name == "Initial temperature of node-1"
        assert derivatives._to_deck().splitlines() == [
            "DERIVATIVES 1",
            "50  ! Initial temperature of node-1",
        ]

    def test_set_derivative_cycle_question(self, tank_type):
        """The question stays settable and drives the number of derivatives."""
        question = "How_many_temperature_levels_nodes_should_be_used_in_the_tank_"
        tank_type.derivatives[question] = 3

        assert tank_type.derivatives[question].value.m == 3
        assert tank_type.derivatives.size == 3
        for i, derivative in enumerate(tank_type.derivatives.values()):
            assert tank_type.derivatives[i] is derivative
        assert tank_type.derivatives._to_deck().splitlines() == [
            "DERIVATIVES 3",
            "50  ! Initial temperature of node-1",
            "50  ! Initial temperature of node-2",
            "50  ! Initial temperature of node-3",
        ]

    @pytest.mark.parametrize(
        "xml",
        sorted(Path("tests/input_files").glob("*.xml")),
        ids=lambda path: path.stem,
    )
    def test_cycle_question_not_in_deck(self, xml):
        """Cycle questions never appear in any block of the deck (#21, #190)."""
        model = TrnsysModel.from_xml(xml)
        deck = model._to_deck()
        questions = [
            sub_cycle.question
            for cycle in model._meta.cycles
            if cycle.is_question
            for sub_cycle in cycle.cycles
        ]
        assert [q for q in questions if q in deck] == []

    def test_trnsysmodel_repr(self, tank_type):
        """Test the __repr__ for :class:`TrnsysModel`."""
        assert (
            repr(tank_type).strip()[-49:]
            == "Type4: Storage Tank; Fixed Inlets, Uniform Losses"
        )

    def test_typecycle_repr(self, tank_type):
        """Test the __repr__ for :class:`TypeCycle`."""
        assert repr(tank_type._meta.cycles[0]) == "output 1 to 13"

    def test_collections_repr(self, tank_type):
        assert repr(tank_type.inputs)
        assert repr(tank_type.outputs)
        assert repr(tank_type.parameters)

    def test_TypeVariable_repr(self, tank_type):
        for a in tank_type.inputs.values():
            assert float(a) == 45.0
            assert (
                repr(a) == "Hot-side temperature; units=C; value=45 °C\nThe"
                " temperature of the fluid flowing into the tank from "
                "the heat source. The inlet location for this hot-side "
                "fluid is one element below the upper auxiliary heating"
                " element."
            )
            break
        for a in tank_type.outputs.values():
            assert float(a) == 0.0
            assert (
                repr(a) == "Temperature to heat source; units=C; value=0 "
                "°C\nThe temperature of the fluid flowing from the"
                " bottom of the storage tank and returning to the heat "
                "source (the temperature of the bottom node)."
            )
            break
        for a in tank_type.parameters.values():
            assert int(a) == 1
            assert (
                repr(a) == "Fixed inlet positions; units=-; value=1\nThe auxiliary"
                " storage tank may operate in one of three modes in "
                "determining the inlet positions of the flow streams. "
                "Mode 1 indicates that the heat source flow enters the "
                "tank in the node located just below the top auxiliary "
                "heating element. The cold source flow enters at the "
                "bottom of the tank. Do not change this parameter."
            )
            break

    def test_set_wrong_type(self, fan_type):
        """Try to assign a complex number should raise a TypeError."""
        with pytest.raises(TypeError):
            fan_type.parameters["Rated_Volumetric_Flow_Rate"] = 2 + 3j

    @pytest.mark.parametrize(
        "type_",
        [
            int,
            "integer",
            "real",
            pytest.param(
                "complex", marks=pytest.mark.xfail(raises=NotImplementedError)
            ),
        ],
    )
    def test_parse_type(self, type_):
        from trnsystor.utils import parse_type

        parse_type(type_)

    def test_int_indexing(self, fan_type):
        print(fan_type.inputs[0])

    def test_copy_trnsys_model(self, fan_type):
        fan_1 = fan_type
        fan_2 = fan_type.copy()

        # check if sub-objects are copies as well.
        fan_1.parameters[0] = 1

        assert id(fan_1) != id(fan_2)
        assert fan_1.parameters[0].value.m != fan_2.parameters[0].value.m

    @pytest.mark.parametrize(
        "mapping",
        [
            {0: 0, 1: 1},
            {
                "Outlet_Fluid_Temperature_Pipe_1": "Hot_side_temperature",
                "Outlet_Fluid_Flowrate_Pipe_1": "Hot_side_flowrate",
            },
            pytest.param(None, marks=pytest.mark.xfail(raises=NotImplementedError)),
        ],
        ids=["int_mapping", "str_mapping", "automapping"],
    )
    def test_connect_to(self, pipe_type: Component, tank_type: Component, mapping):
        pipe_type.invalidate_connections()
        pipe_type.connect_to(tank_type, mapping=mapping)
        for key, value in mapping.items():
            if pipe_type.outputs[key].is_connected:
                assert pipe_type.outputs[key] == tank_type.inputs[value].predecessor
                assert tank_type.inputs[value] in pipe_type.outputs[key].successors

        # test that connecting to anything else than a TrnsysModel raises a
        # TypeError exception
        with pytest.raises(TypeError):
            pipe_type.connect_to(0)

        # connecting to objects already connected should raise an error
        with pytest.raises(ValueError):
            pipe_type.connect_to(tank_type, mapping=mapping)

    def test_connect_eqcollection_to_type(self, fan_type, tank_type):
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        ec = EquationCollection(Equation.from_expression("my=b"))
        ec.set_canvas_position((50, 50))
        ec.connect_to(fan_type, mapping={0: 0}, link_style_kwargs={})

        assert ec.predecessors

    def test_to_deck_with_connected(self, fan_type):
        fan_2 = fan_type.copy()
        fan_type.connect_to(fan_2, mapping={0: 0, 1: 1})

        print(fan_2._to_deck())

    def test_magic_type_variables(self, fan_type):
        for input in fan_type.inputs.values():
            assert input * 2 == float(input) * 2
            assert input + 2 == float(input) + 2
            assert input - 2 == float(input) - 2

    def test_external_file_logical_units(self):
        """The parameter named by the proforma must agree with ASSIGN (#26)."""
        ctx = DeckContext()
        readers = [
            ("Type15-2", 1),
            ("Type9c", 8),
            ("Type15-3", 1),
            ("Type107-simplified", 2),
        ]
        for unit, (xml, index) in enumerate(readers, start=30):
            model = TrnsysModel.from_xml(f"tests/input_files/{xml}.xml", ctx=ctx)
            model.external_files[0] = f"data {unit}.txt"
            assert model.parameters[index].value.m == unit

            block = parse(model._to_deck()).units[0]
            assert block.parameters.values[index] == str(unit)
            assert block.external_files[0].logical_unit == unit
            assert block.external_files[0].path == f"data {unit}.txt"

    def test_external_file_unit_edits(self):
        model = TrnsysModel.from_xml(
            "tests/input_files/Type15-3.xml", ctx=DeckContext()
        )
        model.parameters["Logical_unit"] = 55
        assert model.external_files[0].logical_unit == 55

        model.external_files[0].logical_unit = 61
        assert model.parameters["Logical_unit"].value.m == 61
        block = parse(model._to_deck()).units[0]
        assert block.parameters.values[1] == "61"
        assert block.external_files[0].logical_unit == 61

    def test_external_file_units_on_copy(self):
        model = TrnsysModel.from_xml(
            "tests/input_files/Type15-3.xml", ctx=DeckContext()
        )
        other = model.copy()
        assert other.external_files[0].logical_unit == 31
        other.external_files[0].logical_unit = 42
        assert other.parameters["Logical_unit"].value.m == 42
        assert model.parameters["Logical_unit"].value.m == 30
        assert model.external_files[0].logical_unit == 30

    def test_external_file_units_after_metadata_update(self):
        from trnsystor.trnsysmodel import MetaData

        model = TrnsysModel.from_xml("tests/input_files/Type9c.xml", ctx=DeckContext())
        assert model.external_files[0].logical_unit == 30
        model.update_meta(MetaData.from_xml("tests/input_files/Type15-3.xml"))
        assert model.parameters["Logical_unit"].value.m == 31
        assert model.external_files[0].logical_unit == 31

    def test_units_in_loaded_deck(self):
        from trnsystor import Deck

        xml = "tests/input_files/Type15-3.xml"
        model = TrnsysModel.from_xml(xml, ctx=DeckContext())
        model.parameters[1] = 31
        deck = Deck.loads(model._to_deck(), proforma_root="tests/input_files")
        loaded = deck.models[0]
        other = TrnsysModel.from_xml(xml, ctx=deck._ctx)
        assert loaded.external_files[0].logical_unit == 31
        assert other.external_files[0].logical_unit != 31

        other.external_files[0].logical_unit = 33
        loaded.parameters[1] = 34
        clone = other.copy()
        assert clone.external_files[0].logical_unit not in {33, 34}
        assert clone.external_files[0].logical_unit == clone.parameters[1].value.m

    def test_copy_keeps_replacements(self):
        from trnsystor.externalfile import ExternalFile

        model = TrnsysModel.from_xml(
            "tests/input_files/Type15-3.xml", ctx=DeckContext()
        )
        key = next(iter(model.external_files))
        model.external_files[key] = ExternalFile(
            "Weather?", "mine.epw", [], "Logical unit", "no", file_counter=iter([47])
        )
        model.parameters["Tilted_Surface_Radiation_Mode"] = Equation("mode", 2)
        clone = model.copy()
        assert clone.external_files[0].value == Path("mine.epw")
        assert isinstance(clone.parameters["Tilted_Surface_Radiation_Mode"], Equation)
        assert clone.external_files[0].logical_unit == clone.parameters[1].value.m

    @pytest.mark.parametrize("symbol", [Equation, Constant])
    @pytest.mark.parametrize("key", ["Logical_unit", 1])
    def test_symbolic_file_unit(self, symbol, key):
        ctx = DeckContext()
        model = TrnsysModel.from_xml("tests/input_files/Type15-3.xml", ctx=ctx)
        value = (
            Constant("lu", 55, ctx=ctx) if symbol is Constant else Equation("lu", "55")
        )
        model.parameters[key] = value
        clone = model.copy()
        for reader in (model, clone):
            parameter = reader.parameters["Logical_unit"]
            if symbol is Constant:
                parameter = parameter.value
            assert isinstance(parameter, symbol)
            assert reader.external_files[0].logical_unit == 55
            block = parse(reader._to_deck()).units[0]
            assert len(block.parameters.values) == 9
            assert block.parameters.values[1] == "lu"
            assert block.external_files[0].logical_unit == 55
            with pytest.raises(ValueError, match="symbolic"):
                reader.external_files[0].logical_unit = 60

    @pytest.mark.parametrize("expression", ["[1,1]", None, "55.5"])
    def test_unresolved_file_unit(self, expression):
        model = TrnsysModel.from_xml(
            "tests/input_files/Type15-3.xml", ctx=DeckContext()
        )
        model.parameters["Logical_unit"] = Equation("lu", expression)
        with pytest.raises(ValueError, match="logical unit"):
            model._to_deck()

    def test_update_meta_keeps_connections(self):
        from trnsystor.trnsysmodel import MetaData

        xml = "tests/input_files/Type146.xml"
        ctx = DeckContext()
        source = TrnsysModel.from_xml(xml, ctx=ctx)
        target = TrnsysModel.from_xml(xml, ctx=ctx)
        other = TrnsysModel.from_xml(xml, ctx=ctx)
        source.connect_to(target, mapping={0: 0})
        source.connect_to(other, mapping={1: 1})
        target.update_meta(MetaData.from_xml(xml))
        source.update_meta(MetaData.from_xml(xml))
        assert target.inputs[0].predecessor is source.outputs[0]
        assert other.inputs[1].predecessor is source.outputs[1]
        assert source.outputs[0].successors == [target.inputs[0]]
        assert parse(target._to_deck()).units[0].inputs.connections[0].raw == "1,1"

        # A proforma without that port must not leave a half-updated graph.
        with pytest.raises(ValueError, match="connected"):
            target.update_meta(MetaData.from_xml("tests/input_files/Type15-3.xml"))
        assert target.inputs[0].predecessor is source.outputs[0]
        assert target.type_number == 146

    def test_reuse_free_units_within_parameter_bounds(self):
        ctx = DeckContext(file_counter=itertools.count(999))
        model = TrnsysModel.from_xml("tests/input_files/Type9c.xml", ctx=ctx)
        clone = model.copy()
        assert model.external_files[0].logical_unit == 999
        assert 30 <= clone.external_files[0].logical_unit < 999
        assert clone.external_files[0].logical_unit == clone.parameters[8].value.m

        # One remaining number in a narrowed interval, then none.
        clone.parameters[8].max = 31
        assert clone.copy().external_files[0].logical_unit == 31
        # Creating a model must not fail: use the next unit above the interval.
        assert clone.copy().external_files[0].logical_unit == 32

    def test_two_files_named_for_one_parameter(self, tmp_path, caplog):
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(Path("tests/input_files/Type15-3.xml").read_text(), "xml")
        extra = copy.copy(soup.externalFile)
        extra.question.string = "Another weather file?"
        soup.externalFiles.append(extra)
        xml = tmp_path / "two.xml"
        xml.write_text(str(soup))
        model = TrnsysModel.from_xml(xml, ctx=DeckContext())
        assert model.parameters[1].value.m == 30
        assert [f.logical_unit for f in model.external_files.values()] == [30, 31]
        assert "Logical unit" in caplog.text

    def test_standalone_external_file_unit(self):
        from trnsystor.externalfile import ExternalFile

        file = ExternalFile("Data?", "data.txt", [], "", "no", file_counter=iter([38]))
        assert file.logical_unit == 38
        file.logical_unit = 39
        assert file.logical_unit == 39

    def test_get_external_file(self, weather_type):
        from trnsystor.externalfile import ExternalFile

        assert isinstance(weather_type.external_files[0], ExternalFile)
        assert isinstance(
            weather_type.external_files["Which_file_contains_the_Energy_weather_data_"],
            ExternalFile,
        )

    def test_set_external_file(self, weather_type):
        """Test setting a different path for external files."""
        from pathlib import Path

        # test set Path behavior
        weather_type.external_files[0] = Path.cwd()
        assert weather_type.external_files[0].value == Path.cwd()

        # test set str behavior
        weather_type.external_files[0] = str(Path.cwd())
        assert weather_type.external_files[0].value == Path.cwd()

        # test unsupported type set
        with pytest.raises(TypeError):
            weather_type.external_files[0] = 1

    def test_datareader(self):
        from trnsystor.trnsysmodel import TrnsysModel

        dr = TrnsysModel.from_xml("tests/input_files/Type9c.xml")
        assert dr._meta.compileCommand == r"df /c"

    def test_set_position(self, fan_type):
        fan_type.set_canvas_position((50, 40))
        assert fan_type.studio.position == Point(50, 40)

    def test_set_link_style_to_itself_error(self, fan_type):
        """Setting a link style on an non-existent connection should raise KeyError."""
        fan_type.invalidate_connections()
        with pytest.raises(KeyError):
            fan_type.set_link_style(fan_type)

    def test_set_link_style_to_itself(self, fan_type):
        fan_type.connect_to(fan_type, mapping={0: 0})
        fan_type.set_link_style(fan_type)

    def test_plot(self, fan_type: TrnsysModel):
        fan_type.plot(show=False)

    def test_set_link_style(self, fan_type):
        fan2 = fan_type.copy()
        fan2.set_canvas_position((100, 100))
        fan_type.connect_to(fan2, mapping={0: 0, 1: 1})
        fan_type.set_link_style(fan2, loc=("top-left", "top-right"))
        [print(stl) for stl in fan_type.link_styles]

        with pytest.raises(ValueError):
            # In case None is passed, should raise Value Error
            fan_type.set_link_style(None, loc=("top-left", "top-right"))

    def test_set_link_path(self, fan_type: Component):
        fan2 = fan_type.copy()
        fan_type.set_canvas_position((80, 80))
        fan2.set_canvas_position((10, 10))
        path = LineString([(80, 80), (15, 80), (10, 10)])
        fan_type.connect_to(
            fan2, mapping={0: 0, 1: 1}, link_style_kwargs={"loc": "best", "path": path}
        )

    def test_set_link_style_best(self, fan_type):
        fan2 = fan_type.copy()
        fan2.set_canvas_position((100, 50))
        fan_type.connect_to(fan2, mapping={0: 0, 1: 1})
        fan_type.set_link_style(fan2, loc="best")
        [print(stl) for stl in fan_type.link_styles]

    @pytest.mark.xfail
    def test_set_anchor_point(self, pipe_type):
        pipe2 = pipe_type.copy()
        pipe_type.connect_to(pipe2, mapping={0: 0})

    def test_affine_transform(self):
        from trnsystor.utils import affine_transform

        geom = Point(10, 10)
        affine_transform(geom, matrix=None)

    def test_get_rgb_int(self):
        from trnsystor.utils import get_rgb_from_int

        assert get_rgb_from_int(9534163) == (211, 122, 145)

    def test_get_int_from_rgb(self):
        from trnsystor.utils import get_int_from_rgb

        assert get_int_from_rgb((211, 122, 145)) == 9534163


class TestCycleQuestionInCollections:
    """Cycle questions are reachable by name only, in every collection (#190)."""

    @pytest.fixture(
        params=[
            ("TYPE24", "inputs"),
            ("TYPE24", "initial_input_values"),
            ("TYPE24", "outputs"),
            ("Type14h", "parameters"),
            ("Type4a", "outputs"),
            ("Type4a", "parameters"),
            ("Type4a", "derivatives"),
        ],
        ids="-".join,
    )
    def case(self, request):
        """Return a model, a collection name, its question key and variables."""
        xml, name = request.param
        model = TrnsysModel.from_xml(f"tests/input_files/{xml}.xml")
        data = getattr(model, name).data
        (question,) = [key for key, var in data.items() if var._is_question]
        return model, name, question, [v for v in data.values() if not v._is_question]

    def test_count_and_iteration(self, case):
        model, name, question, variables = case
        collection = getattr(model, name)

        assert list(collection.values()) == variables
        assert question not in list(collection)
        assert len(collection) == collection.size == len(variables)

    def test_positional_get(self, case):
        model, name, _, variables = case
        collection = getattr(model, name)

        assert [collection[i] for i in range(len(variables))] == variables
        assert collection[-1] is variables[-1]
        assert collection[:] == variables
        with pytest.raises(IndexError):
            collection[len(variables)]

    def test_positional_set(self, case):
        model, name, question, variables = case
        collection = getattr(model, name)
        answer = collection[question].value.m

        for value in (5, collection[question].value):
            with pytest.raises(IndexError):
                collection[len(variables)] = value
        assert getattr(model, name)[question].value.m == answer
        assert getattr(model, name).size == len(variables)

        collection[-1] = 1
        assert variables[-1].value.m == 1

    def test_question_by_name(self, case):
        model, name, question, variables = case

        assert question in getattr(model, name)
        getattr(model, name)[question] = 3
        assert getattr(model, name)[question].value.m == 3
        assert getattr(model, name).size > len(variables)

    def test_copy_keeps_question(self, case):
        model, name, question, variables = case
        collection = getattr(model, name)
        updated = type(collection)()
        updated.update(collection)

        for new in (collection.copy(), updated, getattr(model.copy(), name)):
            assert question in new
            assert new.size == len(variables)

    def test_connect_to_question_raises(self, tank_type, pipe_type):
        with pytest.raises(IndexError):
            tank_type.connect_to(pipe_type, mapping={tank_type.outputs.size: 0})
        assert not tank_type.is_connected


class TestStatements:
    def test_statement_class(self):
        from trnsystor.statement.statement import Statement

        statement = Statement()
        assert print(statement) is None

    def test_version_statement(self):
        from trnsystor.statement.version import Version

        ver = Version(v=(17, 3))
        assert ver._to_deck() == "VERSION 17.3"

    def test_simulation_statement(self):
        from trnsystor.statement.simulation import Simulation

        simul = Simulation(0, 8760, 1)
        assert simul._to_deck() == "SIMULATION 0 8760 1"

    def test_tolerances_statement(self):
        from trnsystor.statement.tolerances import Tolerances

        tol = Tolerances(0.001, 0.001)
        assert tol._to_deck() == "TOLERANCES 0.001 0.001"

    def test_limits_statement(self):
        from trnsystor.statement.limites import Limits

        lim = Limits(20, 50)
        assert lim._to_deck() == "LIMITS 20 50 20"

    def test_dfq_statement(self):
        from trnsystor.statement.dfq import DFQ

        dfq_statement = DFQ(3)
        assert dfq_statement._to_deck() == "DFQ 3"

    def test_width_statement(self):
        from trnsystor.statement.width import Width

        width_statement = Width(80)
        assert width_statement._to_deck() == "WIDTH 80"
        with pytest.raises(ValueError):
            Width(1000)

    def test_nocheck_statement(self, fan_type):
        from trnsystor.statement.nocheck import NoCheck

        fan_type.copy()
        fan_type._unit = 1  # we need to force the id to one here
        no_check = NoCheck(inputs=list(fan_type.inputs.values()))
        assert (
            no_check._to_deck() == "NOCHECK 7\n1, 1\t1, 2\t1, 3\t1, 4\t1, 5\t1, 6\t1, 7"
        )

        with pytest.raises(ValueError):
            # check exceeding input limits. Multiply list by 10.
            no_check = NoCheck(inputs=list(fan_type.inputs.values()) * 10)

    def test_nolist_statement(self):
        from trnsystor.statement.nolist import NoList

        no_list = NoList(active=True)
        assert no_list._to_deck() == "NOLIST"
        no_list = NoList(active=False)
        assert no_list._to_deck() == ""

    @pytest.mark.parametrize("classmethod", ["all", "debug_template", "basic_template"])
    def test_control_cards(self, classmethod):
        """Call different class methods on ControlCards."""
        from trnsystor.controlcards import ControlCards

        cc = getattr(ControlCards, classmethod)()
        print(cc._to_deck())

    def test_nancheck_statement(self):
        from trnsystor.statement.nancheck import NaNCheck

        nan_check = NaNCheck(n=1)
        assert nan_check._to_deck() == "NAN_CHECK 1"
        nan_check = NaNCheck(n=0)
        assert nan_check._to_deck() == "NAN_CHECK 0"

    def test_overwritecheck_statement(self):
        from trnsystor.statement.overwritecheck import OverwriteCheck

        nan_check = OverwriteCheck(n=1)
        assert nan_check._to_deck() == "OVERWRITE_CHECK 1"
        nan_check = OverwriteCheck(n=0)
        assert nan_check._to_deck() == "OVERWRITE_CHECK 0"

    def test_timereport_statement(self):
        from trnsystor.statement.timereport import TimeReport

        nan_check = TimeReport(n=1)
        assert nan_check._to_deck() == "TIME_REPORT 1"
        nan_check = TimeReport(n=0)
        assert nan_check._to_deck() == "TIME_REPORT 0"


class TestConstantsAndEquations:
    @pytest.fixture
    def equation(self):
        from trnsystor.statement.equation import Equation

        equa1 = Equation()

        return equa1

    @pytest.fixture
    def equation_block(self):
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        equa1 = Equation.from_expression("TdbAmb = [011,001]")
        equa2 = Equation.from_expression("rhAmb = [011,007]")
        equa3 = Equation.from_expression("Tsky = [011,004]")
        equa4 = Equation.from_expression("vWind = [011,008]")

        equa_col_1 = EquationCollection([equa1, equa2, equa3, equa4], name="test")
        return equa_col_1

    @pytest.fixture
    def constant(self):
        from trnsystor.statement.constant import Constant

        c_1 = Constant()

        assert c_1.constant_number > 1
        return c_1

    @pytest.fixture
    def constant_block(self):
        from trnsystor.collections.constant import ConstantCollection
        from trnsystor.statement.constant import Constant

        c_1 = Constant.from_expression("A = 1", doc="A is a constant")
        c_2 = Constant.from_expression("B = 2")
        c_3 = Constant.from_expression("C = A * B + 2")

        c_block = ConstantCollection([c_1, c_2, c_3], name="test constants")

        return c_block

    def test_symbolic_expression(self, tank_type, fan_type):
        from trnsystor.statement.constant import Constant

        name = "var_a"
        exp = "log(a) + (b / 12 - c) * d"
        from trnsystor.statement.equation import Equation

        start = Equation("start", 0)
        cp = Constant("specific_heat", 4.19)
        eq = Equation.from_symbolic_expression(
            name, exp, *(tank_type.outputs[0], start, fan_type.outputs[0], cp)
        )
        print(eq)

    def test_symbolic_expression_2(self, tank_type, fan_type):
        from trnsystor.statement.equation import Equation

        build_loop = "QBuildingLoop"
        cap = "capacity"
        load = "load"

        exp_build_loop = "Lt(l, c)*l + Ge(l, c)*c"
        eq = Equation.from_symbolic_expression(build_loop, exp_build_loop, *(load, cap))
        print(eq)

    def test_malformed_symbolic_expression(self, tank_type, fan_type):
        """Pass only two args while expression asks for 3."""
        name = "var_a"
        exp = "log(a) + b / 12 - c"
        from trnsystor.statement.equation import Equation

        start = Equation("start", 0)
        with pytest.raises(AttributeError):
            Equation.from_symbolic_expression(name, exp, (tank_type.outputs[0], start))

    def test_empty_equationcollection(self):
        from trnsystor.collections.equation import EquationCollection

        eq = EquationCollection()
        assert eq is not None

    def test_equation_collection(self, equation_block):
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        equa_col_2 = EquationCollection(list(equation_block.values()), name="test2")

        assert equation_block.name != equa_col_2.name
        assert equation_block.size == 4
        assert equation_block._to_deck() == equation_block._to_deck()

        # An equal sign needs to be included in an expression
        with pytest.raises(ValueError):
            Equation.from_expression("TdbAmb : [011,001]")

    def test_update_equation_collection(self, equation_block):
        """Test different .update() recipes."""
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        list_equations = list(equation_block.values())

        ec = EquationCollection(name="my equation block")

        # from a list
        ec.update(list_equations)
        assert len(ec) == 4

        # from a dict
        ec.update({eq.name: eq for eq in list_equations})
        assert len(ec) == 4

        # from a single Equation
        eq_x = Equation.from_expression("A=2")
        ec.update(eq_x)
        assert len(ec) == 5

        # raises error if dict value is other than :class:`Equation`
        with pytest.raises(TypeError):
            ec.update({"test": float})

        # update with more than one dicts.
        ec.update(list_equations, F=list_equations)

    def test_equation_with_typevariable(self, fan_type):
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        fan_type._unit = 1
        equa1 = Equation("T_out", fan_type.outputs[0])
        EquationCollection([equa1])
        assert str(equa1) == "T_out = [1, 1]"

    def test_two_unnamed_equationcollection(self, fan_type):
        """Make sure objects with same name=None can be created."""
        from trnsystor.collections.equation import EquationCollection
        from trnsystor.statement.equation import Equation

        eq1 = Equation("A", fan_type.outputs[0])
        EquationCollection([eq1])
        EquationCollection([eq1])

    def test_constant_collection(self, constant_block):
        from trnsystor.collections.constant import ConstantCollection

        c_block_2 = ConstantCollection(
            list(constant_block.values()), name="test c block"
        )
        assert constant_block.name != c_block_2.name
        assert constant_block.size == 3
        assert str(constant_block)
        assert str(c_block_2)
        print(constant_block)

    def test_update_constant_collection(self, constant_block):
        """Test different .update() recipes."""
        from trnsystor.collections.constant import ConstantCollection
        from trnsystor.statement.constant import Constant

        list_constants = list(constant_block.values())

        cc = ConstantCollection(name="my constant block")

        # from a list
        cc.update(list_constants)
        assert len(cc) == 3

        # from a dict
        cc.update({cts.name: cts for cts in list_constants})
        assert len(cc) == 3

        # from a single Equation
        cts_x = Constant.from_expression("D=2")
        cc.update(cts_x)
        assert len(cc) == 4

        # raises error if dict value is other than :class:`Equation`
        with pytest.raises(TypeError):
            cc.update({"test": float})

        # update with more than one dicts.
        cc.update(list_constants, F=list_constants)

    def test_eq_number(self, equation):
        assert equation.eq_number > 1

    def test_eq_idx(self, equation_block):
        for equation in equation_block.values():
            assert equation.idx >= 0

    def test_eq_one_based_idx(self, equation_block):
        for equation in equation_block.values():
            assert equation.one_based_idx >= 1

    def test_eq_is_connected(self, equation_block):
        for equation in equation_block.values():
            assert equation.is_connected is False

        # connect and assert again; they should be connected
        equation_block.connect_to(equation_block, mapping={0: 0, 1: 1, 2: 2, 3: 3})
        for i, equation in enumerate(equation_block.values()):
            assert equation.is_connected is True
            assert equation.predecessor == equation_block[i]


class TestDeck:
    @pytest.fixture(scope="class")
    def deck_file(self):
        return "tests/input_files/test_deck.dck"

    @pytest.fixture(scope="class")
    def pvt_deck(self, deck_file):
        from trnsystor.deck import Deck

        return Deck.read_file(deck_file, proforma_root="tests/input_files")

    @pytest.fixture(scope="class")
    def irregular_deck(self):
        from trnsystor.deck import Deck

        file = "tests/input_files/Case600h10.dck"
        return Deck.read_file(file, proforma_root="tests/input_files")

    @pytest.fixture(scope="class")
    def G(self, pvt_deck):
        return pvt_deck.graph

    @pytest.mark.xfail(raises=ValueError)
    def test_irregular_deck(self, irregular_deck):
        assert irregular_deck

    def test_update_with_model(self, weather_type, tank_type, pipe_type):
        from trnsystor.controlcards import ControlCards
        from trnsystor.deck import Deck

        cc = ControlCards.basic_template()
        dck = Deck("test", control_cards=cc)

        # update with single component
        dck.update_models(weather_type)
        assert len(dck.models) == 1

        # update with list of components
        dck.update_models([tank_type, pipe_type])
        assert len(dck.models) == 3

    def test_deck_graph(self, G):
        import matplotlib
        import networkx as nx

        matplotlib.use("Agg")
        assert not nx.is_empty(G)
        pos = {
            unit: (pos.x, pos.y) if pos else (50, 50)
            for unit, pos in G.nodes(data="pos")
        }
        nx.draw_networkx(G, pos=pos)

    @pytest.mark.xfail(
        "pygraphviz" not in sys.modules,
        reason="Skipping this test on Travis CI.",
    )
    def test_deck_graphviz(self, G):
        import matplotlib
        import networkx as nx

        matplotlib.use("Agg")
        pos = nx.nx_agraph.graphviz_layout(G, "dot")
        nx.draw_networkx(G, pos=pos)

    def test_cycles(self, G):
        import networkx as nx

        cycles = nx.find_cycle(G)
        print(cycles)

    @pytest.mark.skip("Known fail")
    def test_print(self, deck_file, pvt_deck):
        with open(deck_file) as f:
            pvt_deck_str = f.read().splitlines()
        assert str(pvt_deck).splitlines() == pvt_deck_str

    def test_save(self, pvt_deck):
        pvt_deck.to_file("test.dck", None, "w")

    @pytest.fixture
    def components_string(self):
        return r"""
        UNIT 3 TYPE  11 Tee Piece
        *$UNIT_NAME Tee Piece
        *$MODEL tests\input_files\Type11h.xml
        *$POSITION 50.0 50.0
        *$LAYER Main
        PARAMETERS 1
        1  ! 1 Tee piece mode
        INPUTS 4
        0,0  ! [unconnected] Tee Piece:Temperature at inlet 1
        flowRateDoubled  ! double:flowRateDoubled -> Tee Piece:Flow rate at inlet 1
        0,0  ! [unconnected] Tee Piece:Temperature at inlet 2
        0,0  ! [unconnected] Tee Piece:Flow rate at inlet 2
        *** INITIAL INPUT VALUES
        20   ! Temperature at inlet 1
        100  ! Flow rate at inlet 1
        20   ! Temperature at inlet 2
        100  ! Flow rate at inlet 2

        * EQUATIONS "double"
        *
        EQUATIONS 1
        flowRateDoubled  =  2*[1, 2]
        *$UNIT_NAME double
        *$LAYER Main
        *$POSITION 50.0 50.0
        *$UNIT_NUMBER 2
        """

    @pytest.mark.parametrize("proforma_root", [None, "tests/input_files"])
    def test_load(self, components_string, proforma_root):
        from trnsystor import Deck

        dck = Deck.loads(components_string, proforma_root=proforma_root)
        assert len(dck.models) == 2


class TestComponent:
    def test_unique_hash(self, fan_type):
        """Copying a component should change its hash."""
        fan_type_2 = fan_type.copy()
        assert hash(fan_type) != hash(fan_type_2)


class TestComponentCollection:
    def test_get_item(self, tank_type, fan_type):
        from trnsystor.collections.components import ComponentCollection

        cc = ComponentCollection([tank_type])
        assert cc.loc[tank_type] == cc.iloc[tank_type.unit_number]
        tank_type._unit = 30
        assert cc.loc[tank_type] == cc.iloc[tank_type.unit_number] == 30
        print(cc.loc.keys())
        print(cc.iloc.keys())
        [print(item) for item in cc]


class TestDeckFormatter:
    @pytest.fixture
    def deck(self):
        from trnsystor.controlcards import ControlCards
        from trnsystor.deck import Deck

        cc = ControlCards.basic_template()
        return Deck("Simple Deck", control_cards=cc)

    def test_type951(self, deck):
        from trnsystor.trnsysmodel import TrnsysModel

        model = TrnsysModel.from_xml("tests/input_files/Type951.xml")
        deck.update_models(model)

        with TemporaryFile("w") as deck_file:
            deck.to_file(deck_file, None, "w")

        with open("test_deck.txt", "w") as deck_file:
            deck.to_file(deck_file, None, "w")

        deck.to_file("test_deck.txt")


class TestCommonTypes:
    @pytest.fixture
    def deck(self, tmp_path):
        from trnsystor.controlcards import ControlCards
        from trnsystor.deck import Deck

        cc = ControlCards.basic_template()
        deck = Deck("Simple Deck", control_cards=cc)
        return deck

    def test_type951(self, deck, tmp_path):
        from trnsystor.deck import Deck
        from trnsystor.trnsysmodel import TrnsysModel

        d = tmp_path / "sub"
        d.mkdir()
        p = d / "deck_type951.txt"

        model = TrnsysModel.from_xml("tests/input_files/Type951.xml")
        deck.update_models(model)
        deck.to_file(p)
        read_deck = Deck.read_file(p, proforma_root="tests/input_files")
        assert p.read_text() == str(read_deck)


class TestStudioCanvas:
    """TODO: complete tests for Canvas LinkStyles and path positioning."""

    @pytest.mark.skip("known bug when copying type brakes cycles.")
    def test_shortest_path(self, tank_type: TrnsysModel, pipe_type: TrnsysModel):
        pipe_type.set_canvas_position((1, 50))
        tank_type.set_canvas_position((100, 50))
        pipe_type.connect_to(tank_type, mapping={0: 0, 1: 1})

        # create second set of Components
        pipe_type2 = pipe_type.copy()
        tank_type2 = tank_type.copy()
        pipe_type2.set_canvas_position((50, 100))
        tank_type2.set_canvas_position((50, 1))
        pipe_type2.connect_to(tank_type2, mapping={0: 0, 1: 1})

        print(pipe_type2.link_styles)


def test_collection_tolerates_values_without_question_flag(tank_type):
    """A slot holding an object that is not a TypeVariable is still iterated."""
    key = next(iter(tank_type.parameters))
    size = tank_type.parameters.size
    tank_type.parameters.data[key] = Constant("n = 1")

    assert key in list(tank_type.parameters)
    assert len(tank_type.parameters) == size
