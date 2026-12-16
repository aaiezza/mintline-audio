"""Authorized, visible, local-network audio control."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mintline-audio")
except PackageNotFoundError:
    __version__ = "dev"
