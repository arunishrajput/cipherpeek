"""Shared building blocks: config loading, the trace schema (PacketEvent, TRACE_COLUMNS),
the trace store, filesystem paths and logging.

Import rules: depends only on the standard library and third-party packages. It must not import
any other cipherpeek subpackage, because every other subpackage imports it.
"""
