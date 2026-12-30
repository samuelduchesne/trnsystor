# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- The logical unit in the parameters of a component now matches the one on its `ASSIGN` line. Previously the parameter kept the default of the proforma, so TRNSYS could not read the file (#26).
- An `ExternalFile` assigned to `model.external_files[...]` now sets the logical unit parameter it designates, and is no longer replaced by the file of the proforma when another parameter changes (#26).
- Loading a deck keeps the logical units of its parameters, including those given as the name of a constant or equation, those outside of the range of the proforma, and `-1` for a disabled file, which is written without an `ASSIGN` line (#26).
- Loading a deck whose files share a logical unit, as written by trnsystor 1.5.0 and earlier, takes the units from the `ASSIGN` lines of the components involved and logs a warning. Units shared by files whose parameter is not the default of the proforma are only reported. Other decks are not modified (#26).
- A proforma whose logical unit defaults to `-1` or `0` creates a component without an `ASSIGN` line. Set the parameter to a logical unit to enable the file (#26).
- `TrnsysModel.update_meta` keeps the connections of a component and the number of its repeated variables (#26).
- Loading a deck into a `DeckContext` that already holds models logs a warning when a logical unit of the deck is used by one of them (#26).
- The `repr` of parameters, inputs, outputs and derivatives no longer fails when a value is a `Constant` or an `Equation` (#26).
- When the number of parameters of a `UNIT` in a deck differs from its proforma, its logical units are taken from its `ASSIGN` lines, and a warning is logged (#26).
- `ASSIGN` lines with an unquoted path are no longer ignored when parsing a deck (#26).
- When a deck has several `UNIT` blocks with the same number, the last one no longer gets the input values of the others (#26).

## [1.5.0] - 2026-10-25

### Added

- `symbolic` optional extra (`pip install trnsystor[symbolic]`) for equation parsing with sympy.
- `viz` optional extra (`pip install trnsystor[viz]`) for plotting with matplotlib.
- `step` argument on `StudioCanvas` to set the routing grid resolution.

### Changed

- **Breaking:** quantities are now `trnsystor.quantity.Quantity` objects instead of `pint.Quantity`. Whole numbers display without a decimal (`20` instead of `20.0`).
- **Breaking:** sympy is no longer installed by default. Install the `symbolic` extra to parse equations into sympy expressions.
- **Breaking:** matplotlib, numpy and pandas are no longer core dependencies. Install the `viz` extra for plotting.
- **Breaking:** requires Python 3.10 or newer.
- **Breaking:** file paths are `pathlib.Path` objects instead of `path.Path`.
- Parsing state now lives in a per-deck `DeckContext` instead of class-level globals, so reading several decks in the same process no longer leaks unit numbers, names or constants between them.
- Deck parsing is split into separate lexer, parser and serialization layers and is faster on large decks.
- Library code no longer prompts with `input()`; it logs warnings instead.
- Link routing on the Studio canvas computes paths on demand instead of building the full grid up front.

### Removed

- **Breaking:** dependencies on `pint`, `path`, `pandas`, `numpy` and `outdated`.

### Fixed

- The bottom-right anchor point on components was mirrored to the bottom-left.
- Saving a deck that contains equations failed when sympy was not installed.

### Security

- Development lockfile now resolves Pillow 13.0.0 on Python 3.11+, fixing GHSA-58r4-6rv3-gfh8 (out-of-bounds access in `_imagingmorph`) and other Pillow advisories. Pillow is not a runtime dependency of trnsystor.

[unreleased]: https://github.com/samuelduchesne/trnsystor/compare/v1.5.0...HEAD
[1.5.0]: https://github.com/samuelduchesne/trnsystor/compare/v1.4.1...v1.5.0
