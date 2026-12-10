"""Importing this package registers every connector."""
from . import ashby, breezy, greenhouse, lever, recruitee, teamtailor, workable, workday  # noqa: F401
from .registry import REGISTRY, get_connector, register  # noqa: F401

ADAPTERS = REGISTRY     # backward-compatible alias
from .ashby import AshbyAdapter  # noqa: E402,F401
from .greenhouse import GreenhouseAdapter  # noqa: E402,F401
from .lever import LeverAdapter  # noqa: E402,F401
