"""conftest.py — Shared fixtures for wikidata database tests."""
import sqlite3
import os

# ---------------------------------------------------------------------------
# Sample data covering every edge-case the test suite needs.
# ---------------------------------------------------------------------------
SAMPLE_ENTITIES = [
    # (id, label, description, has_child, lat, lon)
    ("Q1", "Wikipedia", "Free online encyclopedia", 1, 48.8566, 2.3522),
    ("Q2", "Albert Einstein", "German-born theoretical physicist", 1, 48.1351, 11.5820),
    ("Q3", None, "Entity with empty description", 0, None, None),
    ("Q4", "Eiffel Tower", "Iconic tower in Paris, France", 1, 48.8584, 2.2945),
    ("Q5", "No Relations Entity", "Entity with no relationships at all", 0, None, None),
    ("Q6", "Multiple Relations", "Entity with relations in every table", 1, 40.7128, -74.0060),
    ("Q7", "Max Label With Lots Of Characters To Test Column Width Limits In The Database Schema", "Short desc", 0, 35.6762, 139.6503),
    ("Q8", "Null Coordinate Entity", "Has coordinates but one is NULL", 0, 51.5074, None),
    ("Q9", "Zero Has Child", "has_child = 0, no coords", 0, 0.0, 0.0),
    ("Q10", "Child Entity", "has_child = 1, has coords", 1, 41.9028, 12.4964),
    ("Q11", "Q Prefix Entity", "Standard Q-prefixed ID", 0, None, None),
    ("Q12", "Entity With Special / Chars", "Label has / and spaces", 0, 0.0, 0.0),
    ("Q13", "Einstein Physics Test", "Albert Einstein's physics work", 0, None, None),
    ("Q14", "Paris Tower Structure", "Tall structure in the city of Paris", 0, None, None),
    ("Q15", "Chemist Researcher", "Polish-French physicist and chemist studying chemistry", 0, None, None),
    ("Q30", "", "", 0, None, None),
]

SAMPLE_RELATIONSHIPS = {
    "instance_of": [
        ("Q1", "Wikimedia project"),
        ("Q2", "Human"),
        ("Q4", "Tower"),
        ("Q6", "Organization"),
        ("Q6", "Scientific entity"),
    ],
    "subclass_of": [
        ("Q2", "Scientist"),
        ("Q4", "Monument"),
        ("Q6", "Association"),
    ],
    "part_of": [
        ("Q4", "Paris"),
        ("Q6", "International network"),
    ],
    "said_to_be_same_as": [
        ("Q1", "Wikipedia (encyclopedia)"),
        ("Q2", "Albert Einstein (scientist)"),
        ("Q6", "Scientific construct"),
    ],
}


def _import_data(db_path: str) -> None:
    """Create tables and populate with sample data."""
    db = sqlite3.connect(db_path)
    db.executescript("""
        CREATE TABLE entity_text (
            id TEXT PRIMARY KEY,
            label TEXT,
            description TEXT
        );
        CREATE TABLE entity_data (
            id TEXT PRIMARY KEY,
            has_child BOOLEAN,
            latitude REAL,
            longitude REAL
        );
        CREATE TABLE instance_of (
            id TEXT NOT NULL,
            instance_of TEXT NOT NULL
        );
        CREATE TABLE subclass_of (
            id TEXT NOT NULL,
            subclass_of TEXT NOT NULL
        );
        CREATE TABLE part_of (
            id TEXT NOT NULL,
            part_of TEXT NOT NULL
        );
        CREATE TABLE said_to_be_same_as (
            id TEXT NOT NULL,
            said_to_be_same_as TEXT NOT NULL
        );
        CREATE INDEX idx_instance_of_id ON instance_of(id);
        CREATE INDEX idx_instance_of_instance_of ON instance_of(instance_of);
        CREATE INDEX idx_subclass_of_id ON subclass_of(id);
        CREATE INDEX idx_subclass_of_subclass_of ON subclass_of(subclass_of);
        CREATE INDEX idx_part_of_id ON part_of(id);
        CREATE INDEX idx_part_of_part_of ON part_of(part_of);
        CREATE INDEX idx_same_as_same ON said_to_be_same_as(said_to_be_same_as);
        CREATE VIRTUAL TABLE entity_text_fts USING fts5(
            id UNINDEXED,
            label,
            description,
            content=entity_text,
            tokenize = 'unicode61 remove_diacritics 2',
            prefix = '2,3'
        );
    """)

    for eid, label, desc, hc, lat, lon in SAMPLE_ENTITIES:
        db.execute(
            "INSERT INTO entity_text (id, label, description) VALUES (?, ?, ?)",
            (eid, label, desc),
        )
        db.execute(
            "INSERT INTO entity_data (id, has_child, latitude, longitude) VALUES (?, ?, ?, ?)",
            (eid, 1 if hc else 0, lat if lat is not None else None, lon if lon is not None else None),
        )

    for tbl, rows in SAMPLE_RELATIONSHIPS.items():
        col = tbl  # column name matches table name in 2-column schema
        db.executemany(
            f"INSERT INTO {tbl} (id, {col}) VALUES (?, ?)",
            rows,
        )

    db.execute("INSERT INTO entity_text_fts(entity_text_fts) VALUES('rebuild')")
    db.commit()
    db.close()


def _get_sample_ids() -> list[str]:
    return [e[0] for e in SAMPLE_ENTITIES]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

import tempfile
import pathlib
import pytest


@pytest.fixture(scope="session")
def sample_db_path(tmp_path_factory):
    """Session-scoped temp database with sample data."""
    db = tmp_path_factory.mktemp("wikidata_test_db") / "sample.db"
    _import_data(str(db))
    return str(db)


@pytest.fixture()
def fresh_sample_db(tmp_path):
    """Per-test temp database (no caching between tests)."""
    db = tmp_path / "fresh.db"
    _import_data(str(db))
    return str(db)


def get_sample_ids() -> list[str]:
    """Return list of sample entity IDs for test data."""
    return _get_sample_ids()


def get_sample_entities() -> dict[str, dict]:
    """Return dict of sample entities keyed by ID."""
    entities = {}
    for eid, label, desc, hc, lat, lon in SAMPLE_ENTITIES:
        entities[eid] = {
            "id": eid,
            "label": label,
            "description": desc,
            "has_child": 1 if hc else 0,
            "latitude": lat if lat is not None else None,
            "longitude": lon if lon is not None else None,
        }
    return entities


def get_sample_relationships() -> dict:
    """Return dict of sample relationships by relation type."""
    return SAMPLE_RELATIONSHIPS
