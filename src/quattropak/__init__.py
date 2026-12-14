"""quattropak: publication-ready figures from multiplex histology images."""
__version__ = "0.7.0b1"  # the only place the version is set; pyproject.toml reads it from here

__all__ = ["render_batch", "expand_batch"]


def __getattr__(name):  # `from quattropak import render_batch` without loading the renderer on every import
    if name in __all__:
        from . import batch

        return getattr(batch, name)
    raise AttributeError(f"module 'quattropak' has no attribute {name!r}")
