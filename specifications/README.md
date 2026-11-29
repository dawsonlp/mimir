# Mimir Specifications

This directory defines the intended service before architecture and implementation
choices are made. The specifications describe required outcomes, not the behavior
of the current Mimir implementation.

## Governing Priority

When requirements conflict, use this order:

1. Reliability and integrity
2. Useful combined retrieval
3. Agent usability
4. Browsing and visualization access
5. Append-only history

A lower-priority concern does not override a higher-priority one.

## Specifications

- [requirements.md](requirements.md) — initial product requirements and constraints

## Status

Draft. The initial principles require human review before architectural work begins.
