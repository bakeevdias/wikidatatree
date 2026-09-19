#!/usr/bin/env python3
"""
Migrate subset.sqlite from TEXT Q-prefixed IDs to INTEGER IDs.

- entity_text.id TEXT → INTEGER PRIMARY KEY
- entity_data.id TEXT → INTEGER PRIMARY KEY
- Relationships consolidated into single edges table:
  edges (id INTEGER, relation_type INTEGER, target INTEGER)
  where relation_type: 0=instance_of, 1=subclass_of, 2=part_of, 3=same_as

Strip leading 'Q' from all id columns, convert to INTEGER.
The 'Q' prefix is re-added in the PHP API (str_pad or "Q".$id).
"""

import sqlite3
import sys
import os
import shutil
import json

RELATION_TYPE_MAP = {
    'instance_of': 0,
    'subclass_of': 1,
    'part_of': 2,
    'said_to_be_same_as': 3,
}

def strip_q_prefix(id_str: str) -> int:
    """Strip leading 'Q' from id and return as int."""
    if isinstance(id_str, int):
        return id_str
    s = str(id_str).strip()
    if s.startswith('Q') or s.startswith('q'):
        s = s[1:]
    return int(s)


def migrate(input_path: str, output_path: str) -> None:
    """Create a new database with INTEGER IDs and consolidated edges table."""
    if os.path.exists(output_path):
        os.remove(output_path)

    # Copy original for reference
    shutil.copy2(input_path, output_path + '.backup')
    print(f"Copied original to {output_path}.backup")

    src = sqlite3.connect(input_path)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(output_path)

    # Create new schema with INTEGER IDs and consolidated edges
    dst.executescript("""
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

    # Migrate entity_text
    for row in src.execute("SELECT * FROM entity_text ORDER BY id"):
        new_id = strip_q_prefix(row['id'])
        dst.execute(
            "INSERT INTO entity_text (id, label, description) VALUES (?, ?, ?)",
            (new_id, row['label'], row['description'])
        )

    # Migrate entity_data
    for row in src.execute("SELECT * FROM entity_data ORDER BY id"):
        new_id = strip_q_prefix(row['id'])
        dst.execute(
            "INSERT INTO entity_data (id, has_child, latitude, longitude) VALUES (?, ?, ?, ?)",
            (new_id, row['has_child'], row['latitude'], row['longitude'])
        )

    # Migrate relationships → consolidated edges table
    src_rel_tables = [
        ('instance_of', 0),
        ('subclass_of', 1),
        ('part_of', 2),
        ('said_to_be_same_as', 3),
    ]
    for src_tbl, rel_type in src_rel_tables:
        for row in src.execute(f"SELECT id, {src_tbl} FROM {src_tbl}"):
            new_id = strip_q_prefix(row['id'])
            target = strip_q_prefix(row[src_tbl])
            dst.execute(
                "INSERT INTO edges (id, relation_type, target) VALUES (?, ?, ?)",
                (new_id, rel_type, target)
            )

    # Rebuild FTS index (id is now INTEGER but stored UNINDEXED)
    dst.execute("INSERT INTO entity_text_fts(entity_text_fts) VALUES('rebuild')")
    dst.commit()
    dst.close()
    src.close()

    # Verify
    print("\n=== Verification ===")
    verify = sqlite3.connect(output_path)
    cur = verify.cursor()

    # Row counts
    for tbl in ['entity_text', 'entity_data', 'edges']:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        print(f"  {tbl}: {cur.fetchone()[0]} rows")

    # ID type check
    cur.execute("SELECT typeof(id), id FROM entity_text LIMIT 5")
    rows = cur.fetchall()
    print(f"\n  entity_text ID types: {[(t, v) for t, v in rows]}")

    # FTS check
    cur.execute("SELECT COUNT(*) FROM entity_text_fts")
    print(f"\n  entity_text_fts: {cur.fetchone()[0]} rows")

    # Sample data
    cur.execute("SELECT * FROM entity_text ORDER BY id")
    print(f"\n  Sample entity_text (first 5):")
    for row in cur.fetchall():
        print(f"    id={row[0]}, label={row[1]!r}, desc={row[2]!r}")

    # Sample relationships (edges)
    cur.execute("SELECT * FROM edges LIMIT 10")
    rows = cur.fetchall()
    if rows:
        print(f"\n  Sample edges (first 10):")
        for row in rows:
            print(f"    id={row[0]}, rel_type={row[1]}, target={row[2]}")

    verify.close()
    print("\nMigration complete.")


if __name__ == '__main__':
    input_path = os.path.expanduser('~/Documents/projects/wikidata/data/subset.sqlite')
    output_path = os.path.expanduser('~/Documents/projects/wikidata/data/subset_integer.sqlite')
    migrate(input_path, output_path)
