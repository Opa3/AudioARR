"""Adapters for external systems.

Each kind of system has its own package with a ``base.py`` that defines the interface
(a ``Protocol``) and the data it exchanges. Concrete adapters live next to it, one module per
system. The rest of AudioARR depends only on the interfaces.
"""
