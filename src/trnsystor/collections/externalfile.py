"""ExternalFileCollection module."""

from __future__ import annotations

import collections
from pathlib import Path
from typing import TYPE_CHECKING

from trnsystor.externalfile import ExternalFile
from trnsystor.utils import standardize_name

if TYPE_CHECKING:
    from trnsystor.trnsysmodel import TrnsysModel


class ExternalFileCollection(collections.UserDict):
    """A collection of :class:`ExternalFile` objects."""

    # The model this collection belongs to, if any
    _model: TrnsysModel | None = None

    def __getitem__(self, key):
        """Get item."""
        if isinstance(key, int):
            value = list(self.data.values())[key]
        elif isinstance(key, slice):
            value = list(self.data.values()).__getitem__(key)
        else:
            value = super().__getitem__(key)
        return value

    def __setitem__(self, key, value):
        """Set item."""
        if isinstance(value, ExternalFile):
            """if a ExternalFile is given, set it and link it to its parameter"""
            if isinstance(key, int):
                key = list(self.data)[key]
            if self._model is None or self._model.external_files is not self:
                super().__setitem__(key, value)
                return
            if value._binding is not None:  # it already belongs to a model
                value = value._detached_copy()
            super().__setitem__(key, value)
            self._model._bind_external_files([value])
        elif isinstance(value, str | Path):
            """a str, or :class:Path is passed"""
            value = Path(value)
            self[key].__setattr__("value", value)
        else:
            raise TypeError(
                f"Cannot set a value of type {type(value)} in this "
                "ExternalFileCollection"
            )

    def __str__(self):
        """Return deck representation of self."""
        return self._to_deck()

    @classmethod
    def from_dict(cls, dictionary):
        """Construct from a dict of :class:`~ExternalFile` objects.

        The object's ``id`` is used as the key.

        Args:
            dictionary (dict): The dict of {key: :class:`~ExternalFile`}
        """
        item = cls()
        for key in dictionary:
            named_key = standardize_name(dictionary[key].question)
            item.__setitem__(named_key, dictionary[key])
        return item

    def _to_deck(self):
        """Return deck representation of self."""
        from trnsystor.serialization.variables import serialize_external_files

        return serialize_external_files(self)
