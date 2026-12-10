from .base import BaseJobSource

REGISTRY: dict[str, type[BaseJobSource]] = {}


def register(cls):
    REGISTRY[cls.provider] = cls
    return cls


def get_connector(provider: str) -> type[BaseJobSource]:
    try:
        return REGISTRY[provider]
    except KeyError:
        raise ValueError(f"No connector registered for '{provider}'. Available: {', '.join(sorted(REGISTRY))}")
