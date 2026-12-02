"""ASSO Arena Backend - Tournament management and execution.

This package implements the Arena backend as defined in:
- PRD §5 (Tournament system)
- ADR-0013 (Arena backend architecture)
- ADR-0012 (Official bench, holdout ledger, certification)

Components:
- entrant_service: Model package upload and validation
- tournament_service: Tournament CRUD and lifecycle management
- job_service: Job queue with atomic claim and finalization
- runner: Tournament execution with isolation support
- api: FastAPI REST endpoints
- auth: Bearer token authentication
- quota: Per-user quota management
- database: SQLAlchemy async database layer
- models: ORM models for all entities
- schemas: Pydantic schemas for API validation
- config: Configuration management
- errors: Arena-specific error types and HTTP mapping
"""

from __future__ import annotations

__version__ = "0.1.0"
