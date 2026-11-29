"""GAIA compatibility layer for the colleague backend.

Exposes the *GAIA app/rover contract* (docs/CONTRACTS.md sections 4 and 5) on top of the colleague's
domain model, so the Flutter app and the tested rover firmware work unchanged against either backend.

Everything here is additive: no colleague module is re-implemented, only adapted. See COMPAT_CHANGES.md.
Keep this file import-free: ``app.compat.models`` is imported by the colleague's model registry.
"""
