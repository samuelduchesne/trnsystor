# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Cycle questions (e.g. the number of tank nodes) are no longer written as an extra row in the `DERIVATIVES` block. In every collection (inputs, initial input values, outputs, parameters and derivatives), they are no longer counted, iterated or reachable by position, only by name ([#190](https://github.com/samuelduchesne/trnsystor/issues/190)).
- Resizing a cycle of a copied model (`model.copy()`) no longer raises an `AssertionError` (#25).
- Setting a value outside of a range that has an infinite bound raises the intended `ValueError` instead of an `OverflowError`. Such a value in a deck no longer aborts loading (#25).
- Initial input values written on the same line as the last input connection are no longer read as extra inputs (#25).
- Loading a deck with units whose number of parameters or inputs is implied by a proforma question (such as Type14 forcing functions, or the inputs of printers) now keeps every value, in order. Previously a value was mistaken for the answer to the question, which corrupted the parameters (#25).
- Parameters, inputs, outputs and derivatives that repeat together are written in the order TRNSYS expects (`Time at point-1`, `Value at point-1`, `Time at point-2`, …) and no longer mix with the variables that follow them. This changes the generated deck of models such as Type4a, Type9c, Type14h, Type15, Type158 and Type647 when they repeat more than once. Scripts that index these collections by position may now get another variable: `outputs[1]` of a Type647 is `Outlet Flowrate-1` instead of `Outlet Temperature-2`. Access variables by name to avoid this (#25).
- Loading a deck logs a warning when a parameter value can't be set, or when a unit has a different number of parameters or inputs than its proforma, instead of ignoring it. It also warns when the parameters and inputs of a unit imply different answers to the same proforma question; both keep all of their values (#25).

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
