"""TypeVariable module."""

import collections
import copy
import re

from bs4 import Tag

from trnsystor.linkstyle import LinkStyle
from trnsystor.quantity import Quantity
from trnsystor.utils import _parse_value, parse_type, standardize_name

# Pre-compiled regex for unit parenthesization
_UNIT_SLASH_RE = re.compile(r"([\s\S\.]*)\/([\s\S\.]*)")


class TypeVariable:
    """TypeVariable class.

    :class:`TypeVariable` is the main object class that handles storage of
    TRNSYS component parameters, inputs, outputs and derivatives. Parameters,
    Inputs, Outputs and Derivatives are all subclasses of TypeVariable.

    * See :class:`Parameter` for more details.
    * See :class:`Input` for more details.
    * See :class:`Output` for more details.
    * See :class:`Derivative` for more details.
    """

    def __init__(
        self,
        val,
        order=None,
        name=None,
        role=None,
        dimension=None,
        unit=None,
        type=None,
        min=None,
        max=None,
        boundaries=None,
        default=None,
        symbol=None,
        definition=None,
        model=None,
    ):
        """Initialize a TypeVariable with the following attributes.

        Args:
            val (int, float, Quantity): The actual value hold by this object.
            order (str): The order of the variable.
            name (str): This name will be seen by the user in the connections
                window and all other variable information windows.
            role (str): The role of the variables such as input, output, etc.
                Changing the role of a standard component requires reprogramming
                and recompiling the component.
            dimension (str): The dimension of the variable (power, temperature,
                etc.): This dimension must be already defined in the unit
                dictionary (refer to section 2.9) to be used. The pre-defined
                dimension 'any' allows to make a variable compatible with any
                other variable: no checks are performed on such variables if the
                user attempts to connect them to other variables.
            unit (str): The unit of the variable that the TRNSYS program
                requires for the specified dimension (C, F, K etc.)
            type (type or str): The type of the variable: Real, integer,
                Boolean, or string.
            min (int, float or Quantity): The minimum value. The minimum
                and maximum can be "-INF" or "+INF" to indicate no limit
                (infinity). +/-INF is the default value.
            max (int, float or Quantity): The maximum value. The minimum
                and maximum can be "-INF" or "+INF" to indicate no limit
                (infinity). +/-INF is the default value.
            boundaries (str): This setting determines if the minimum and maximum
                are included or not in the range. choices are "[;]", "[;[",
                "];]" ,"];["
            default (int, float or Quantity): the default value of the
                variable. The default value is replaced by the initial value for
                the inputs and derivatives and suppressed for the outputs.
            symbol (str): The symbol of the unit (not used).
            definition (str): A short description of the variable.
            model (TrnsysModel): the TrnsysModel this TypeVariable belongs to.
        """
        super().__init__()
        self._is_question = False
        # number of variables in the deck that a question was answered from
        self._deck_count: int | None = None
        self._iscycle = False
        self._iscyclebase = False
        self._cycle_key: tuple | None = None  # position within a repeated cycle
        self._idx: int | None = None  # precomputed index
        self.order = order
        self.name = name
        self.role = role
        self.dimension = dimension
        self.unit = unit if unit is None else _UNIT_SLASH_RE.sub(r"(\1)/(\2)", unit)
        self.type = type
        self.min = min
        self.max = max
        self.boundaries = boundaries
        self.default = default
        self.symbol = symbol
        self.definition = (
            definition if definition is None else " ".join(definition.split())
        )
        self.value = _parse_value(
            val, self.type, self.unit, (self.min, self.max), self.name
        )
        self.model = model  # the TrnsysModel this TypeVariable belongs to.

    @classmethod
    def from_tag(cls, tag, model=None):
        """Class method to create a TypeVariable from an XML tag.

        Args:
            tag (Tag): The XML tag with its attributes and contents.
            model (TrnsysModel): The model.
        """
        role = tag.find("role").text
        val = tag.find("default").text
        try:
            val = float(val)
        except ValueError:
            # could not convert string to float.
            if val in {"STEP", "START"}:
                val = 1
            elif val == "STOP":
                val = 8760
        _type = parse_type(tag.find("type").text)
        attr = {attr.name: attr.text for attr in tag if isinstance(attr, Tag)}
        attr.update({"model": model})
        if role == "parameter":
            return Parameter(_type(val), **attr)
        elif role == "input":
            return Input(_type(val), **attr)
        elif role == "output":
            return Output(_type(val), **attr)
        elif role == "derivative":
            return Derivative(_type(val), **attr)
        else:
            raise NotImplementedError(f'The role "{role}" is not yet supported.')

    def __float__(self):
        """Return magnitude of self."""
        if isinstance(self.value, Quantity):
            return float(self.value.m)
        if self.value is None:
            return 0.0
        return float(str(self.value))

    def __int__(self):
        """Return int(self)."""
        if isinstance(self.value, Quantity):
            return int(self.value.m)
        if self.value is None:
            return 0
        return int(float(str(self.value)))

    def __mul__(self, other):
        """Return self * other."""
        return float(self) * other

    def __add__(self, other):
        """Return self + other."""
        return float(self) + other

    def __sub__(self, other):
        """Return self - other."""
        return float(self) - other

    def _parse_types(self):
        for attr, value in self.__dict__.items():
            if attr in ["default", "max", "min"]:
                parsed_value = _parse_value(
                    value, self.type, self.unit, (self.min, self.max)
                )
                self.__setattr__(attr, parsed_value)
            if attr in ["order"]:
                self.__setattr__(attr, int(value))

    @property
    def _sort_key(self):
        """Key sorting the variables of a role as they appear in the deck.

        The rows of a cycle are repeated together (t1, v1, t2, v2, ...) where the
        first of those rows stands in the proforma.
        """
        return self._cycle_key or (self.order, 0, self.order)

    def copy(self):
        """TypeVariable: Make a copy of :attr:`self`."""
        new_self = copy.copy(self)
        return new_self

    def _require_model(self):
        """Return the associated model, raising if it is None."""
        if self.model is None:
            raise ValueError(f"TypeVariable '{self.name}' has no associated model")
        return self.model

    @property
    def is_connected(self):
        """Whether or not this TypeVariable is connected to another TypeVariable.

        Checks if self is in any keys
        """
        return self.predecessor is not None

    @property
    def predecessor(self):
        """Other TypeVariable from which this Input TypeVariable is connected.

        Predecessors
        """
        model = self._require_model()
        graph = model._ctx.graph
        if len(graph) == 0:
            return None
        predecessors = []
        for pre in graph.predecessors(model):
            for key in graph[pre][model]:
                if self in key:
                    u, _v = key
                    predecessors.append(u)
        if len(predecessors) > 1:
            raise Exception(f"An Input cannot have {predecessors} predecessors")
        elif predecessors:
            return next(iter(predecessors))
        else:
            return None

    @property
    def idx(self):
        """Get the 0-based variable index of self."""
        # Fast path: use precomputed index if available
        if self._idx is not None:
            return self._idx
        # Fallback: compute from metadata
        model = self._require_model()
        if model._meta is None:
            raise ValueError(f"Model '{model.name}' has no metadata")
        variables = model._meta.variables
        ordered_dict = collections.OrderedDict(
            (
                standardize_name(variables[attr].name),
                [variables[attr], 0],
            )
            for attr in sorted(
                filter(
                    lambda kv: isinstance(variables[kv], self.__class__)
                    and variables[kv]._iscyclebase is False,
                    variables,
                ),
                key=lambda key: variables[key]._sort_key,
            )
            if not variables[attr]._iscyclebase
        )
        for i, value in enumerate(ordered_dict.values()):
            value[1] = i

        return ordered_dict[standardize_name(self.name)][1]

    @property
    def one_based_idx(self):
        """Get the 1-based variable index of self such as it appears in Trnsys."""
        return self.idx + 1

    def connect_to(self, other, link_style_kwargs=None):
        """Connect a single TypeVariable to TypeVariable `other`.

        Important:
            Keep in mind that since python traditionally uses 0-based indexing,
            the same logic is used in this package even though TRNSYS uses
            traditionally 1-based indexing. The package will internally handle
            the 1-based index in the output *.dck* file.

        Examples:
            Connect two :class:`TypeVariable` objects together

            >>> pipe_1.outputs['Outlet_Air_Temperature'].connect_to(
            >>>     other=pipe2.intputs['Inlet_Air_Temperature']
            >>> )

        Args:
            other (TypeVariable): The other object.

        Raises:
            TypeError: When trying to connect to anything other than a
                :class:`TrnsysModel`.
        """
        if link_style_kwargs is None:
            link_style_kwargs = {}
        if not isinstance(other, TypeVariable):
            raise TypeError("Only `TypeVariable` objects can be connected together")

        u = self
        v = other

        loc = link_style_kwargs.pop("loc", "best")
        self_model = self._require_model()
        other_model = other._require_model()
        self_model._ctx.graph.add_edge(
            u_for_edge=self_model,
            v_for_edge=other_model,
            key=(u, v),
            LinkStyle=LinkStyle(self_model, other_model, loc=loc, **link_style_kwargs),
        )

    def __repr__(self):
        """Return repr(self)."""
        try:
            return (
                f"{self.name}; units={self.unit}; "
                f"value={self.value:~P}\n{self.definition}"
            )
        except Exception:
            return (
                f"{self.name}; units={self.unit}; value={self.value}\n{self.definition}"
            )


class Parameter(TypeVariable):
    """A subclass of :class:`TypeVariable` specific to parameters."""

    def __init__(self, val, **kwargs):
        """A subclass of :class:`TypeVariable` specific to parameters."""
        super().__init__(val, **kwargs)

        self._parse_types()


class Input(TypeVariable):
    """A subclass of :class:`TypeVariable` specific to inputs."""

    def __init__(self, val, **kwargs):
        """A subclass of :class:`TypeVariable` specific to inputs."""
        super().__init__(val, **kwargs)

        self._parse_types()


class InitialInputValue(TypeVariable):
    """A subclass of :class:`TypeVariable` specific to Initial Input Values."""

    def __init__(self, val, **kwargs):
        """A subclass of :class:`TypeVariable` specific to inputs."""
        super().__init__(val, **kwargs)

        self._parse_types()


class Output(TypeVariable):
    """A subclass of :class:`TypeVariable` specific to outputs."""

    def __init__(self, val, **kwargs):
        """A subclass of :class:`TypeVariable` specific to outputs."""
        super().__init__(val, **kwargs)

        self._parse_types()

    @property
    def is_connected(self) -> bool:
        """Return True of self has any successor."""
        return len(self.successors) > 0

    @property
    def successors(self):
        """Other TypeVariables to which this TypeVariable is connected. Successors."""
        model = self._require_model()
        graph = model._ctx.graph
        successors = []
        for suc in graph.successors(model):
            for key in graph[model][suc]:
                if self in key:
                    _u, v = key
                    successors.append(v)
        return successors


class Derivative(TypeVariable):
    """Derivatives class.

    the DERIVATIVES for a given :class:`TrnsysModel` specify initial values,
    such as the initial temperatures of various nodes in a thermal storage tank
    or the initial zone temperatures in a multi zone building.
    """

    def __init__(self, val, **kwargs):
        """A subclass of :class:`TypeVariable` specific to derivatives."""
        super().__init__(val, **kwargs)

        self._parse_types()
