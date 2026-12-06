"""Specialist analyzers (procurement, compliance, logistics, monitor) and the conductor for composite jobs.

Every specialist is a registered analyzer (so an MCP tool is generated for it) and appends one call-log entry
to Envelope.specialist_calls: {specialist, input_hash, output_hash, latency_ms, model}. All specialist data in
this repository is SYNTHETIC (tests/fixtures/specialists, fictional vendors) and labelled as such.
"""
