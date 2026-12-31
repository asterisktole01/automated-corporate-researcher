"""Repository layer supporting SQLite locally and Supabase PostgreSQL in deployment."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from pydantic import TypeAdapter
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from corp_researcher.schemas import AuditMetadata, CompensationRow, FilingMetadata
from corp_researcher.storage.models import ExtractionRunRecord

_ROWS_ADAPTER = TypeAdapter(list[CompensationRow])


@dataclass(frozen=True)
class StoredRun:
    """Hydrated domain objects for a persisted extraction run."""

    filing: FilingMetadata
    rows: list[CompensationRow]
    audit: AuditMetadata


def normalize_database_url(database_url: str) -> str:
    """Normalize Postgres/SQLite URLs and URL-encode raw special chars in DB passwords."""
    cleaned = database_url.strip().strip('"').strip("'").strip()
    if cleaned.startswith("postgres://"):
        cleaned = cleaned.replace("postgres://", "postgresql+psycopg://", 1)
    elif cleaned.startswith("postgresql://"):
        cleaned = cleaned.replace("postgresql://", "postgresql+psycopg://", 1)

    if cleaned.startswith("postgresql+psycopg://"):
        scheme, rest = cleaned.split("://", 1)
        slash_idx = rest.find("/")
        authority = rest if slash_idx == -1 else rest[:slash_idx]
        path_part = "" if slash_idx == -1 else rest[slash_idx:]
        if "@" in authority:
            userinfo, hostport = authority.rsplit("@", 1)
            if ":" in userinfo:
                user, raw_pass = userinfo.split(":", 1)
                safe_pass = quote(unquote(raw_pass), safe="")
                cleaned = f"{scheme}://{user}:{safe_pass}@{hostport}{path_part}"
    return cleaned


class Repository:
    """Cache-first persistence repository for extraction runs."""

    def __init__(self, database_url: str = "sqlite:///./data/researcher.db") -> None:
        database_url = normalize_database_url(database_url)

        if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
            db_path = Path(database_url.removeprefix("sqlite:///"))
            db_path.parent.mkdir(parents=True, exist_ok=True)
        if database_url.startswith("sqlite") and ":memory:" in database_url:
            self._engine = create_engine(
                database_url,
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
        elif database_url.startswith("sqlite"):
            self._engine = create_engine(
                database_url,
                connect_args={"check_same_thread": False},
            )
        else:
            self._engine = create_engine(
                database_url,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 5},
            )
        self.backend_name = "sqlite" if database_url.startswith("sqlite") else "postgresql"

    def init_db(self) -> None:
        """Create tables if they do not exist."""
        SQLModel.metadata.create_all(self._engine)

    def _hydrate(self, record: ExtractionRunRecord) -> StoredRun:
        filing = FilingMetadata.model_validate_json(record.filing_json)
        rows = _ROWS_ADAPTER.validate_json(record.rows_json)
        audit = AuditMetadata.model_validate_json(record.audit_json)
        return StoredRun(filing=filing, rows=rows, audit=audit)

    def get_cached_run(
        self,
        *,
        cik: str,
        accession_number: str,
        prompt_version: str,
    ) -> StoredRun | None:
        """Return a cached run for (cik, accession_number, prompt_version) if present."""
        with Session(self._engine) as session:
            stmt = select(ExtractionRunRecord).where(
                ExtractionRunRecord.cik == cik,
                ExtractionRunRecord.accession_number == accession_number,
                ExtractionRunRecord.prompt_version == prompt_version,
            )
            record = session.exec(stmt).first()
            return self._hydrate(record) if record is not None else None

    def get_run(self, run_id: str) -> StoredRun | None:
        """Fetch a stored run by its ``run_id``."""
        with Session(self._engine) as session:
            stmt = select(ExtractionRunRecord).where(ExtractionRunRecord.run_id == run_id)
            record = session.exec(stmt).first()
            return self._hydrate(record) if record is not None else None

    def list_runs(self, *, limit: int = 20) -> list[StoredRun]:
        """List recent extraction runs ordered newest first."""
        with Session(self._engine) as session:
            stmt = (
                select(ExtractionRunRecord)
                .order_by(ExtractionRunRecord.created_at.desc())  # type: ignore[attr-defined]
                .limit(limit)
            )
            records = session.exec(stmt).all()
            return [self._hydrate(r) for r in records]

    def save_run(
        self,
        *,
        filing: FilingMetadata,
        rows: list[CompensationRow],
        audit: AuditMetadata,
    ) -> StoredRun:
        """Persist or update an extraction run."""
        rows_json = json.dumps([r.model_dump(mode="json") for r in rows])
        record = ExtractionRunRecord(
            run_id=audit.run_id,
            ticker=filing.ticker,
            cik=filing.cik,
            accession_number=filing.accession_number,
            prompt_version=audit.prompt_version,
            created_at=audit.created_at,
            filing_json=filing.model_dump_json(),
            rows_json=rows_json,
            audit_json=audit.model_dump_json(),
        )
        with Session(self._engine) as session:
            existing = session.exec(
                select(ExtractionRunRecord).where(ExtractionRunRecord.run_id == audit.run_id)
            ).first()
            if existing is not None:
                existing.filing_json = record.filing_json
                existing.rows_json = record.rows_json
                existing.audit_json = record.audit_json
                session.add(existing)
            else:
                session.add(record)
            session.commit()
        return StoredRun(filing=filing, rows=rows, audit=audit)
