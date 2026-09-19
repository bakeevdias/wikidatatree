"""conftest.py — Shared fixtures for wikidata database tests."""
import sqlite3
import os

# ---------------------------------------------------------------------------
# Sample data covering every edge-case the test suite needs.
# Relationship targets are entities with IDs 100-112 (consolidated into edges table).
# ---------------------------------------------------------------------------
SAMPLE_ENTITIES = [
    # (id, label, description, has_child, lat, lon)
    (1, "Wikipedia", "Free online encyclopedia", 1, 48.8566, 2.3522),
    (2, "Albert Einstein", "German-born theoretical physicist", 1, 48.1351, 11.5820),
    (3, None, "Entity with empty description", 0, None, None),
    (4, "Eiffel Tower", "Iconic tower in Paris, France", 1, 48.8584, 2.2945),
    (5, "No Relations Entity", "Entity with no relationships at all", 0, None, None),
    (6, "Multiple Relations", "Entity with relations in every table", 1, 40.7128, -74.0060),
    (7, "Max Label With Lots Of Characters To Test Column Width Limits In The Database Schema", "Short desc", 0, 35.6762, 139.6503),
    (8, "Null Coordinate Entity", "Has coordinates but one is NULL", 0, 51.5074, None),
    (9, "Zero Has Child", "has_child = 0, no coords", 0, 0.0, 0.0),
    (10, "Child Entity", "has_child = 1, has coords", 1, 41.9028, 12.4964),
    (11, "Q Prefix Entity", "Standard Q-prefixed ID", 0, None, None),
    (12, "Entity With Special / Chars", "Label has / and spaces", 0, 0.0, 0.0),
    (13, "Einstein Physics Test", "Albert Einstein's physics work", 0, None, None),
    (14, "Paris Tower Structure", "Tall structure in the city of Paris", 0, None, None),
    (15, "Chemist Researcher", "Polish-French physicist and chemist studying chemistry", 0, None, None),
    (30, "", "", 0, None, None),
    # Relationship target entities (consolidated into edges table)
    (100, "Wikimedia project", "", 0, None, None),
    (101, "Human", "", 0, None, None),
    (102, "Tower", "", 0, None, None),
    (103, "Organization", "", 0, None, None),
    (104, "Scientific entity", "", 0, None, None),
    (105, "Scientist", "", 0, None, None),
    (106, "Monument", "", 0, None, None),
    (107, "Association", "", 0, None, None),
    (108, "Paris", "", 0, None, None),
    (109, "International network", "", 0, None, None),
    (110, "Wikipedia (encyclopedia)", "", 0, None, None),
    (111, "Albert Einstein (scientist)", "", 0, None, None),
    (112, "Scientific construct", "", 0, None, None),
]

SAMPLE_RELATIONSHIPS = {
    "instance_of": {
        1: [100],
        2: [101],
        4: [102],
        6: [103, 104],
    },
    "subclass_of": {
        2: [105],
        4: [106],
        6: [107],
    },
    "part_of": {
        4: [108],
        6: [109],
    },
    "said_to_be_same_as": {
        1: [110],
        2: [111],
        6: [112],
    },
}


def _import_data(db_path: str) -> None:
    """Create tables and populate with sample data."""
    db = sqlite3.connect(db_path)
    db.executescript("""
        CREATE TABLE entity_text (
            id INTEGER PRIMARY KEY,
            label TEXT,
            description TEXT
        );
        CREATE TABLE entity_data (
            id INTEGER PRIMARY KEY,
            has_child BOOLEAN,
            latitude REAL,
            longitude REAL
        );
        CREATE TABLE edges (
            id INTEGER NOT NULL,
            relation_type INTEGER NOT NULL,
            target INTEGER NOT NULL,
            PRIMARY KEY (id, relation_type, target)
        ) WITHOUT ROWID;
        CREATE INDEX idx_edges_target ON edges(target, relation_type, id);
        CREATE VIRTUAL TABLE entity_text_fts USING fts5(
            id UNINDEXED,
            label,
            description UNINDEXED,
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

    # Insert edges data (consolidated relationships)
    edges_data = []
    for tbl, rel_type in [("instance_of", 0), ("subclass_of", 1), ("part_of", 2), ("said_to_be_same_as", 3)]:
        for eid, target_ids in SAMPLE_RELATIONSHIPS[tbl].items():
            for target_id in target_ids:
                edges_data.append((eid, rel_type, target_id))

    db.executemany(
        "INSERT INTO edges (id, relation_type, target) VALUES (?, ?, ?)",
        edges_data,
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
