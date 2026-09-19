#!/usr/bin/env python3
"""
Migrate subset.sqlite from TEXT Q-prefixed IDs to INTEGER IDs.

- entity_text.id TEXT → INTEGER PRIMARY KEY
- entity_data.id TEXT → INTEGER PRIMARY KEY
- instance_of.id TEXT → INTEGER, instance_of TEXT stays
- subclass_of.id TEXT → INTEGER, subclass_of TEXT stays
- part_of.id TEXT → INTEGER, part_of TEXT stays
- said_to_be_same_as.id TEXT → INTEGER, said_to_be_same_as TEXT stays

Strip leading 'Q' from all id columns, convert to INTEGER.
The 'Q' prefix is re-added in the PHP API (str_pad or "Q".$id).
"""

import sqlite3
import sys
import os
import shutil
import json

def strip_q_prefix(id_str: str) -> int:
    """Strip leading 'Q' from id and return as int."""
    if isinstance(id_str, int):
        return id_str
    s = str(id_str).strip()
    if s.startswith('Q') or s.startswith('q'):
        s = s[1:]
    return int(s)


def migrate(input_path: str, output_path: str) -> None:
    """Create a new database with INTEGER IDs."""
    if os.path.exists(output_path):
        os.remove(output_path)
    
    # Copy original for reference
    shutil.copy2(input_path, output_path + '.backup')
    print(f"Copied original to {output_path}.backup")

    src = sqlite3.connect(input_path)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(output_path)

    # Create new schema with INTEGER IDs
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
        CREATE TABLE instance_of (
            id INTEGER NOT NULL,
            instance_of TEXT NOT NULL
        );
        CREATE TABLE subclass_of (
            id INTEGER NOT NULL,
            subclass_of TEXT NOT NULL
        );
        CREATE TABLE part_of (
            id INTEGER NOT NULL,
            part_of TEXT NOT NULL
        );
        CREATE TABLE said_to_be_same_as (
            id INTEGER NOT NULL,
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

    # Migrate relationship tables (id→INTEGER, value stays TEXT)
    rel_tables = ['instance_of', 'subclass_of', 'part_of', 'said_to_be_same_as']
    for tbl in rel_tables:
        for row in src.execute(f"SELECT id, {tbl} FROM {tbl}"):
            new_id = strip_q_prefix(row['id'])
            value = row[tbl]  # TEXT label
            dst.execute(
                f"INSERT INTO {tbl} (id, {tbl}) VALUES (?, ?)",
                (new_id, value)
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
    for tbl in ['entity_text', 'entity_data', 'instance_of', 'subclass_of', 'part_of', 'said_to_be_same_as']:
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

    # Sample relationships
    for tbl in rel_tables:
        cur.execute(f"SELECT * FROM {tbl} LIMIT 3")
        rows = cur.fetchall()
        if rows:
            print(f"\n  Sample {tbl}:")
            for row in rows:
                print(f"    id={row[0]}, {tbl}={row[1]!r}")

    verify.close()
    print("\nMigration complete.")


if __name__ == '__main__':
    input_path = os.path.expanduser('~/Documents/projects/wikidata/data/subset.sqlite')
    output_path = os.path.expanduser('~/Documents/projects/wikidata/data/subset_integer.sqlite')
    migrate(input_path, output_path)
