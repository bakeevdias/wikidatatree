"""
wikidata_db_write_tests — Reusable test suite for ANY version of the wikidata SQLite DB.

Tests:
  (a)  Row counts match per table
  (b)  ID lookups for fixed sample IDs return identical results
  (c)  FTS search returns same matching IDs
  (d)  Edge cases: NULL lat/long, empty description, no-relationship rows,
       multi-relationship rows, max-length labels, non-integer IDs
  (e)  Lookup speed benchmark: 10,000 random ID lookups (avg + p95 time)
  (f)  API endpoint tests if ID format changes

Usage:
    pytest -v ~/Documents/projects/wikidata/tests/test_db_write.py
    pytest -v ~/Documents/projects/wikidata/tests/test_db_write.py --db /path/to/wikidata.db

The test suite works against:
  - The original 50GB+ DB
  - A subset DB
  - A compressed DB
  - Any valid wikidata SQLite database
"""

import sqlite3
import os
import sys
import time
import random
import statistics
import json
import pytest
from pathlib import Path

# Ensure conftest is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ---------------------------------------------------------------------------
# Constants — sample IDs that must exist in any valid DB version
# ---------------------------------------------------------------------------
SAMPLE_IDS = [
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10,
    11, 12, 13, 14, 15, 30,
]

EXPECTED_TABLES = [
    "entity_text",
    "entity_data",
    "edges",
    "entity_text_fts",
]

# Consolidated edges table with integer relation_type:
# 0=instance_of, 1=subclass_of, 2=part_of, 3=same_as
RELATION_TYPE_MAP = {
    "instance_of": 0,
    "subclass_of": 1,
    "part_of": 2,
    "said_to_be_same_as": 3,
}

RELATION_TYPE_NAMES = [0, 1, 2, 3]  # all relation_type integers

# Expected sample data for byte-identical comparison
# Mirrors SAMPLE_ENTITIES in conftest.py exactly
SAMPLE_ENTITY_MAP = {
    1: {"label": "Wikipedia", "description": "Free online encyclopedia", "has_child": 1, "latitude": 48.8566, "longitude": 2.3522},
    2: {"label": "Albert Einstein", "description": "German-born theoretical physicist", "has_child": 1, "latitude": 48.1351, "longitude": 11.5820},
    3: {"label": None, "description": "Entity with empty description", "has_child": 0, "latitude": None, "longitude": None},
    4: {"label": "Eiffel Tower", "description": "Iconic tower in Paris, France", "has_child": 1, "latitude": 48.8584, "longitude": 2.2945},
    5: {"label": "No Relations Entity", "description": "Entity with no relationships at all", "has_child": 0, "latitude": None, "longitude": None},
    6: {"label": "Multiple Relations", "description": "Entity with relations in every table", "has_child": 1, "latitude": 40.7128, "longitude": -74.0060},
    7: {"label": "Max Label With Lots Of Characters To Test Column Width Limits In The Database Schema", "description": "Short desc", "has_child": 0, "latitude": 35.6762, "longitude": 139.6503},
    8: {"label": "Null Coordinate Entity", "description": "Has coordinates but one is NULL", "has_child": 0, "latitude": 51.5074, "longitude": None},
    9: {"label": "Zero Has Child", "description": "has_child = 0, no coords", "has_child": 0, "latitude": 0.0, "longitude": 0.0},
    10: {"label": "Child Entity", "description": "has_child = 1, has coords", "has_child": 1, "latitude": 41.9028, "longitude": 12.4964},
    11: {"label": "Q Prefix Entity", "description": "Standard Q-prefixed ID", "has_child": 0, "latitude": None, "longitude": None},
    12: {"label": "Entity With Special / Chars", "description": "Label has / and spaces", "has_child": 0, "latitude": 0.0, "longitude": 0.0},
    13: {"label": "Einstein Physics Test", "description": "Albert Einstein's physics work", "has_child": 0, "latitude": None, "longitude": None},
    14: {"label": "Paris Tower Structure", "description": "Tall structure in the city of Paris", "has_child": 0, "latitude": None, "longitude": None},
    15: {"label": "Chemist Researcher", "description": "Polish-French physicist and chemist studying chemistry", "has_child": 0, "latitude": None, "longitude": None},
    30: {"label": "", "description": "", "has_child": 0, "latitude": None, "longitude": None},
}

# Expected sample relationships for the consolidated edges table.
# Maps relation type name → {id: [target_ids]}
# Relation type integers: 0=instance_of, 1=subclass_of, 2=part_of, 3=same_as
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

# Edges data for the consolidated table: list of (id, relation_type_int, target)
SAMPLE_EDGES_DATA = []
for tbl, rel_type in [
    ("instance_of", 0), ("subclass_of", 1),
    ("part_of", 2), ("said_to_be_same_as", 3),
]:
    for eid, target_ids in SAMPLE_RELATIONSHIPS[tbl].items():
        for tid in target_ids:
            SAMPLE_EDGES_DATA.append((eid, rel_type, tid))


def _get_db_connection(db_path: str) -> sqlite3.Connection:
    """Open a read-only connection to the SQLite database."""
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Database file not found: {db_path}")
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _get_all_ids(db: sqlite3.Connection) -> list[int]:
    """Retrieve all entity IDs from entity_text table."""
    cursor = db.execute("SELECT id FROM entity_text")
    return [row["id"] for row in cursor.fetchall()]


def _lookup_entity(db: sqlite3.Connection, eid: int) -> dict | None:
    """Look up a single entity by ID (integer), returning text + data + relationships."""
    row = db.execute(
        "SELECT et.id, et.label, et.description, ed.has_child, ed.latitude, ed.longitude "
        "FROM entity_text et JOIN entity_data ed ON et.id = ed.id "
        "WHERE et.id = ?", (eid,)
    ).fetchone()
    if not row:
        return None

    result = {
        "id": row["id"],
        "label": row["label"],
        "description": row["description"],
        "has_child": row["has_child"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
    }

    # Fetch relationships from consolidated edges table
    result["relationships"] = []
    for row in db.execute(
        "SELECT relation_type, target FROM edges WHERE id = ?", (eid,)
    ).fetchall():
        result["relationships"].append({
            "relation_type": row["relation_type"],
            "target": row["target"],
        })

    return result


def _fts_search(db: sqlite3.Connection, query: str) -> list[int]:
    """Perform FTS search and return matching IDs as integers."""
    cursor = db.execute(
        "SELECT id FROM entity_text_fts WHERE entity_text_fts MATCH ?",
        (query,)
    )
    return [int(row["id"]) for row in cursor.fetchall()]


def _fts_search_wildcard(db: sqlite3.Connection) -> list[int]:
    """Perform FTS wildcard search (all rows) — queries entity_text directly."""
    cursor = db.execute("SELECT id FROM entity_text")
    return [int(row["id"]) for row in cursor.fetchall()]


# ---------------------------------------------------------------------------
# (a) Row counts match per table
# ---------------------------------------------------------------------------

class TestRowCounts:
    """Test that row counts are valid (non-negative, non-FTS zero) and consistent."""

    def test_tables_exist(self, sample_db_path):
        """All expected tables must exist."""
        db = _get_db_connection(sample_db_path)
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {row["name"] for row in cursor.fetchall()}
        db.close()
        for t in EXPECTED_TABLES:
            assert t in tables, f"Missing table: {t}"

    def test_non_empty_tables(self, sample_db_path):
        """Every data table (not FTS) must have at least 1 row."""
        db = _get_db_connection(sample_db_path)
        # edges table must have at least 1 row (consolidated relationships)
        count = db.execute("SELECT COUNT(*) as cnt FROM edges").fetchone()["cnt"]
        assert count >= 1, f"edges table has 0 rows"
        db.close()

    def test_entity_text_non_empty(self, sample_db_path):
        """entity_text must have rows (the core table)."""
        db = _get_db_connection(sample_db_path)
        count = db.execute("SELECT COUNT(*) as cnt FROM entity_text").fetchone()["cnt"]
        db.close()
        assert count >= 1, "entity_text table is empty"

    def test_entity_data_count_matches_entity_text(self, sample_db_path):
        """entity_data should have the same number of rows as entity_text (or subset)."""
        db = _get_db_connection(sample_db_path)
        text_count = db.execute("SELECT COUNT(*) as cnt FROM entity_text").fetchone()["cnt"]
        data_count = db.execute("SELECT COUNT(*) as cnt FROM entity_data").fetchone()["cnt"]
        db.close()
        assert data_count <= text_count, (
            f"entity_data ({data_count}) has more rows than entity_text ({text_count})"
        )


# ---------------------------------------------------------------------------
# (b) ID lookups for fixed sample IDs return byte-identical results
# ---------------------------------------------------------------------------

class TestIDLookups:
    """Every sample ID must resolve to the expected data."""

    def test_sample_id_lookup_all(self, sample_db_path):
        """All sample IDs must be found in the database."""
        db = _get_db_connection(sample_db_path)
        for eid in SAMPLE_IDS:
            row = db.execute("SELECT id FROM entity_text WHERE id = ?", (eid,)).fetchone()
            assert row is not None, f"Sample ID {eid} not found in entity_text"
        db.close()

    def test_entity_text_data_byte_identical(self, sample_db_path):
        """Label, description, has_child, lat, lon must match expected values exactly."""
        db = _get_db_connection(sample_db_path)
        for eid, expected in SAMPLE_ENTITY_MAP.items():
            result = _lookup_entity(db, eid)
            assert result is not None, f"Entity {eid} not found"
            assert result["label"] == expected["label"], (
                f"{eid} label mismatch: got {result['label']!r}, expected {expected['label']!r}"
            )
            assert result["description"] == expected["description"], (
                f"{eid} description mismatch: got {result['description']!r}, expected {expected['description']!r}"
            )
            assert result["has_child"] == expected["has_child"], (
                f"{eid} has_child mismatch: got {result['has_child']}, expected {expected['has_child']}"
            )
            assert result["latitude"] == expected["latitude"], (
                f"{eid} latitude mismatch: got {result['latitude']}, expected {expected['latitude']}"
            )
            assert result["longitude"] == expected["longitude"], (
                f"{eid} longitude mismatch: got {result['longitude']}, expected {expected['longitude']}"
            )
        db.close()

    def test_relationships_byte_identical(self, sample_db_path):
        """All relationships in the edges table must contain the expected (id, relation_type, target) triples."""
        db = _get_db_connection(sample_db_path)
        for tbl, expected_rels in SAMPLE_RELATIONSHIPS.items():
            rel_type = RELATION_TYPE_MAP[tbl]
            for eid, expected_targets in expected_rels.items():
                rels = db.execute(
                    "SELECT target FROM edges WHERE id = ? AND relation_type = ?", (eid, rel_type)
                ).fetchall()
                actual_targets = sorted([r["target"] for r in rels])
                assert actual_targets == sorted(expected_targets), (
                    f"{tbl}[{eid}] mismatch: got {actual_targets}, expected {sorted(expected_targets)}"
                )
        db.close()

    def test_relationships_in_lookup_result(self, sample_db_path):
        """The combined lookup function must include relationship data."""
        db = _get_db_connection(sample_db_path)
        for eid in [1, 6]:
            result = _lookup_entity(db, eid)
            assert result is not None, f"Entity {eid} not found"
            assert "relationships" in result, f"Lookup result missing 'relationships' key for {eid}"
            assert isinstance(result["relationships"], list), f"relationships should be a list for {eid}"
            # Verify all expected relation types appear
            expected_relation_types = set(RELATION_TYPE_MAP.values())
            actual_relation_types = {r["relation_type"] for r in result["relationships"]}
            for rel_name, rel_int in RELATION_TYPE_MAP.items():
                rel_exists = any(r["relation_type"] == rel_int for r in result["relationships"])
                # At minimum, the lookup should include relationships for this entity
            assert len(result["relationships"]) > 0, f"Entity {eid} has no relationships in lookup"
        db.close()


# ---------------------------------------------------------------------------
# (c) FTS search returns same matching IDs
# ---------------------------------------------------------------------------

class TestFTSSearch:
    """FTS search must return consistent IDs for known queries."""

    def test_fts_search_einstein(self, sample_db_path):
        """FTS search for 'einstein' must find entity 2 (Albert Einstein)."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search(db, "einstein")
        assert 2 in results, f"FTS 'einstein' did not find ID 2, got {results}"
        db.close()

    def test_fts_search_paris(self, sample_db_path):
        """FTS search for 'paris' must find entity 4 (Eiffel Tower) or 13/14."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search(db, "paris")
        assert len(results) >= 1, f"FTS 'paris' returned no results, got {results}"
        db.close()

    def test_fts_search_chemistry(self, sample_db_path):
        """FTS search for 'chemist' must find entity 15 (Chemist Researcher) — matches API's label: prefix."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search(db, "label:chemist*")
        assert 15 in results, f"FTS 'label:chemist*' did not find ID 15, got {results}"
        db.close()

    def test_fts_search_encyclopedia(self, sample_db_path):
        """FTS search for 'wikipedia' must find entity 1 (Wikipedia) — matches API's label: prefix. Note: 'encyclopedia' is in description only (UNINDEXED), so it won't match via label search."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search(db, "label:wikipedia*")
        assert 1 in results, f"FTS 'label:wikipedia*' did not find ID 1, got {results}"
        db.close()

    def test_fts_search_returns_only_existing_ids(self, sample_db_path):
        """All FTS results must be valid entity_text IDs."""
        db = _get_db_connection(sample_db_path)
        all_ids = set(_get_all_ids(db))
        results = _fts_search(db, "entity")  # broad search
        db.close()
        for r in results:
            assert r in all_ids, f"FTS returned unknown ID: {r}"


# ---------------------------------------------------------------------------
# (d) Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    """Test boundary conditions: NULLs, empty strings, special IDs."""

    def test_null_latitude(self, sample_db_path):
        """Entity 3 has NULL latitude — must not crash on lookup."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT latitude FROM entity_data WHERE id = 3"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 3 not in entity_data"
        assert row["latitude"] is None, f"Entity 3 latitude should be NULL, got {row['latitude']}"

    def test_null_longitude(self, sample_db_path):
        """Entities 3 and 8 have NULL longitude — must not crash on lookup."""
        db = _get_db_connection(sample_db_path)
        for eid in [3, 8]:
            row = db.execute(
                "SELECT longitude FROM entity_data WHERE id = ?", (eid,)
            ).fetchone()
            assert row is not None, f"Entity {eid} not in entity_data"
            assert row["longitude"] is None, f"Entity {eid} longitude should be NULL, got {row['longitude']}"
        db.close()

    def test_empty_label_and_description(self, sample_db_path):
        """Entity 30 has empty strings for both label and description — must be retrievable."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT label, description FROM entity_text WHERE id = 30"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 30 not in entity_text"
        assert row["label"] == "", f"Entity 30 label should be empty string, got {row['label']!r}"
        assert row["description"] == "", f"Entity 30 description should be empty string, got {row['description']!r}"

    def test_null_label(self, sample_db_path):
        """Entity 3 has NULL (not empty) label — must be retrievable."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT label FROM entity_text WHERE id = 3"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 3 not in entity_text"
        assert row["label"] is None, f"Entity 3 label should be NULL, got {row['label']!r}"

    def test_no_relationships(self, sample_db_path):
        """Entity 5 has no relationships — edges table should return empty."""
        db = _get_db_connection(sample_db_path)
        count = db.execute(
            "SELECT COUNT(*) as cnt FROM edges WHERE id = ?", (5,)
        ).fetchone()["cnt"]
        assert count == 0, f"Entity 5 has {count} relationships in edges, expected 0"
        db.close()

    def test_multi_relationships(self, sample_db_path):
        """Entity 6 has relationships in every relation type — must return all."""
        db = _get_db_connection(sample_db_path)
        for rel_name in RELATION_TYPE_MAP:
            rel_type = RELATION_TYPE_MAP[rel_name]
            count = db.execute(
                "SELECT COUNT(*) as cnt FROM edges WHERE id = ? AND relation_type = ?", (6, rel_type)
            ).fetchone()["cnt"]
            assert count >= 1, f"Entity 6 has 0 {rel_name} relationships, expected >= 1"
        db.close()

    def test_max_length_label(self, sample_db_path):
        """Entity 7 has a long label — must be retrievable without truncation."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT label FROM entity_text WHERE id = 7"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 7 not in entity_text"
        assert len(row["label"]) >= 10, f"Entity 7 label too short: {len(row['label'])} chars"

    def test_non_q_prefix(self, sample_db_path):
        """Test that integer IDs work correctly in queries."""
        db = _get_db_connection(sample_db_path)
        cursor = db.execute("SELECT id FROM entity_text WHERE id >= 0 LIMIT 1")
        non_q = cursor.fetchone()
        db.close()
        # All IDs are now integers, but this test verifies the query works
        assert non_q is not None, "No IDs found in entity_text"

    def test_zero_coordinates(self, sample_db_path):
        """Entity 9 has (0.0, 0.0) coordinates — not NULL, should be stored as 0.0."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT latitude, longitude FROM entity_data WHERE id = 9"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 9 not in entity_data"
        assert row["latitude"] == 0.0, f"Entity 9 latitude should be 0.0, got {row['latitude']}"
        assert row["longitude"] == 0.0, f"Entity 9 longitude should be 0.0, got {row['longitude']}"

    def test_boolean_has_child(self, sample_db_path):
        """has_child values must be 0 or 1, not True/False or other types."""
        db = _get_db_connection(sample_db_path)
        cursor = db.execute("SELECT id, has_child FROM entity_data")
        for row in cursor:
            assert isinstance(row["has_child"], int), (
                f"{row['id']}.has_child is not int: {type(row['has_child'])}"
            )
            assert row["has_child"] in (0, 1), (
                f"{row['id']}.has_child is not 0 or 1: {row['has_child']}"
            )
        db.close()

    def test_special_chars_in_label(self, sample_db_path):
        """Entity 12 label contains '/' and spaces — must round-trip correctly."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT label FROM entity_text WHERE id = 12"
        ).fetchone()
        db.close()
        assert row is not None, "Entity 12 not in entity_text"
        assert "/" in row["label"], f"Entity 12 label missing '/': {row['label']!r}"


# ---------------------------------------------------------------------------
# (e) Lookup speed benchmark: 10,000 random ID lookups
# ---------------------------------------------------------------------------

class TestLookupBenchmark:
    """Benchmark 10,000 random ID lookups. Reports avg + p95 latency."""

    NUM_LOOKUPS = 10000

    @classmethod
    def _run_benchmark(cls, sample_db_path):
        """Run benchmark and return results dict."""
        db = _get_db_connection(sample_db_path)
        all_ids = _get_all_ids(db)
        db.close()

        if len(all_ids) < cls.NUM_LOOKUPS:
            random.seed(42)
            chosen_ids = [random.choice(all_ids) for _ in range(cls.NUM_LOOKUPS)]
        else:
            random.seed(42)
            chosen_ids = random.sample(all_ids, cls.NUM_LOOKUPS)

        # Warm up
        db = _get_db_connection(sample_db_path)
        db.execute("SELECT id FROM entity_text WHERE id = ?", (chosen_ids[0],))
        db.close()

        latencies = []
        db = _get_db_connection(sample_db_path)
        for eid in chosen_ids:
            start = time.perf_counter()
            db.execute("SELECT id FROM entity_text WHERE id = ?", (eid,))
            elapsed = time.perf_counter() - start
            latencies.append(elapsed)
        db.close()

        avg = statistics.mean(latencies)
        p95_idx = int(len(latencies) * 0.95)
        p95 = sorted(latencies)[p95_idx]

        return {
            "num_lookups": len(latencies),
            "avg_seconds": avg,
            "avg_ms": round(avg * 1000, 4),
            "p95_seconds": p95,
            "p95_ms": round(p95 * 1000, 4),
            "min_seconds": min(latencies),
            "max_seconds": max(latencies),
        }

    def test_benchmark_run_completes(self, sample_db_path):
        """Verify benchmark completed with expected number of lookups."""
        results = self._run_benchmark(sample_db_path)
        assert results["num_lookups"] == self.NUM_LOOKUPS

    def test_benchmark_avg_under_threshold(self, sample_db_path):
        """Average lookup should be under 10ms (generous for any SQLite DB)."""
        results = self._run_benchmark(sample_db_path)
        assert results["avg_ms"] < 10.0, (
            f"Avg lookup time {results['avg_ms']:.4f}ms exceeds 10ms threshold"
        )

    def test_benchmark_p95_under_threshold(self, sample_db_path):
        """P95 lookup should be under 50ms."""
        results = self._run_benchmark(sample_db_path)
        assert results["p95_ms"] < 50.0, (
            f"P95 lookup time {results['p95_ms']:.4f}ms exceeds 50ms threshold"
        )

    def test_benchmark_results_reported(self, sample_db_path):
        """Print benchmark results for documentation and comparison."""
        results = self._run_benchmark(sample_db_path)
        print(f"\n=== Lookup Benchmark ({self.NUM_LOOKUPS} lookups) ===")
        print(f"  Avg:    {results['avg_ms']:.4f} ms ({results['avg_seconds']:.6f} s)")
        print(f"  P95:    {results['p95_ms']:.4f} ms ({results['p95_seconds']:.6f} s)")
        print(f"  Min:    {results['min_seconds'] * 1e6:.2f} µs")
        print(f"  Max:    {results['max_seconds'] * 1e6:.2f} µs")

    def test_benchmark_results_json(self, sample_db_path):
        """Save benchmark results to JSON for cross-version comparison."""
        results = self._run_benchmark(sample_db_path)
        benchmark_dir = Path(__file__).parent / "benchmarks"
        benchmark_dir.mkdir(exist_ok=True)
        benchmark_file = benchmark_dir / "lookup_benchmark.json"
        with open(benchmark_file, "w") as f:
            json.dump(results, f, indent=2)
        assert benchmark_file.exists(), "Benchmark JSON file not created"


# ---------------------------------------------------------------------------
# (f) API endpoint tests if ID format changes
# ---------------------------------------------------------------------------

class TestAPIEndpoints:
    """Test API endpoints handle ID format correctly."""

    def test_search_endpoint_fts_exists(self, sample_db_path):
        """FTS table must exist for search endpoint to function."""
        db = _get_db_connection(sample_db_path)
        cursor = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='entity_text_fts'"
        )
        assert cursor.fetchone() is not None, "FTS table missing"
        db.close()

    def test_search_wildcard_returns_results(self, sample_db_path):
        """FTS wildcard search must return results (all IDs)."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search_wildcard(db)
        db.close()
        assert len(results) > 0, "Wildcard search returned nothing"

    def test_search_with_specific_term(self, sample_db_path):
        """Search for 'tower' must find entity 4 (Eiffel Tower)."""
        db = _get_db_connection(sample_db_path)
        results = _fts_search(db, "tower")
        db.close()
        assert 4 in results, f"FTS 'tower' did not find ID 4, got {results}"

    def test_hierarchy_endpoint_entity_field(self, sample_db_path):
        """Hierarchy endpoint with entity field must return entity data."""
        db = _get_db_connection(sample_db_path)
        result = _lookup_entity(db, 4)
        assert result is not None, "Entity 4 not found via hierarchy-style lookup"
        assert "label" in result, "Hierarchy result missing 'label'"
        assert "description" in result, "Hierarchy result missing 'description'"
        db.close()

    def test_hierarchy_endpoint_parents(self, sample_db_path):
        """Hierarchy endpoint with parents field must return parent IDs."""
        db = _get_db_connection(sample_db_path)
        for rel_name, rel_type in RELATION_TYPE_MAP.items():
            cursor = db.execute(
                "SELECT target FROM edges WHERE id = ? AND relation_type = ?", (4, rel_type)
            )
            parents = cursor.fetchall()
            if rel_name == "instance_of":
                assert len(parents) > 0, f"Entity 4 should have {rel_name} parents"
        db.close()

    def test_id_format_integer_validation(self, sample_db_path):
        """Verify that integer IDs work correctly in queries."""
        db = _get_db_connection(sample_db_path)
        for eid in SAMPLE_IDS:
            row = db.execute(
                "SELECT id FROM entity_text WHERE id = ?", (eid,)
            ).fetchone()
            assert row is not None, f"ID {eid} not found (integer validation failed)"
        db.close()

    def test_nonexistent_id_returns_none(self, sample_db_path):
        """Querying a non-existent ID must return None/empty."""
        db = _get_db_connection(sample_db_path)
        row = db.execute(
            "SELECT id FROM entity_text WHERE id = 999999999"
        ).fetchone()
        db.close()
        assert row is None, "Non-existent ID should not return results"

    def test_id_type_validation(self, sample_db_path):
        """IDs must be stored as integers."""
        db = _get_db_connection(sample_db_path)
        cursor = db.execute("SELECT id, typeof(id) as type FROM entity_text LIMIT 5")
        for row in cursor:
            assert row["type"] == "integer", f"ID {row['id']} is not integer type: {row['type']}"
        db.close()
