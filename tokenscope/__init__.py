"""tokenscope - measure a model served over an OpenAI-compatible endpoint.

Every number this package reports carries its provenance: MEASURED means the
server said so or a clock said so, DERIVED means tokenscope counted the stream
itself, UNMEASURED means the check could not establish the fact at all.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
