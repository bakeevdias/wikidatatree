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

-- Consolidated relationship table
-- relation_type: 0=instance_of, 1=subclass_of, 2=part_of, 3=same_as
CREATE TABLE edges (
    id INTEGER NOT NULL,
    relation_type INTEGER NOT NULL,
    target INTEGER NOT NULL,
    PRIMARY KEY (id, relation_type, target)
) WITHOUT ROWID;

CREATE INDEX idx_edges_target ON edges(target, relation_type, id);

-- FTS5 for full-text search
CREATE VIRTUAL TABLE entity_text_fts USING fts5(
    id UNINDEXED,
    label,
    description UNINDEXED,
    content=entity_text,
    tokenize = 'unicode61 remove_diacritics 2',
    prefix = '2,3'
);
