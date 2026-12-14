PRAGMA foreign_keys = ON;

CREATE TABLE schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE plan_space (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'archived')),
    head_revision INTEGER NOT NULL DEFAULT 0 CHECK (head_revision >= 0),
    forked_from_space_id INTEGER NULL,
    forked_from_revision INTEGER NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT NULL,
    FOREIGN KEY (forked_from_space_id) REFERENCES plan_space(id)
);

CREATE TABLE stage (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    space_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence >= 1),
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'sealed')),
    opened_revision INTEGER NOT NULL,
    sealed_revision INTEGER NULL,
    sealed_snapshot_id INTEGER NULL,
    created_at TEXT NOT NULL,
    sealed_at TEXT NULL,
    UNIQUE (space_id, sequence),
    UNIQUE (space_id, key),
    UNIQUE (space_id, id),
    FOREIGN KEY (space_id) REFERENCES plan_space(id)
);

CREATE UNIQUE INDEX ux_stage_one_active
ON stage(space_id)
WHERE status = 'active';

CREATE TABLE topic (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    space_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('open', 'active', 'blocked', 'done', 'cancelled')
    ),
    sort_key TEXT NOT NULL,
    created_revision INTEGER NOT NULL,
    updated_revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT NULL,
    origin_topic_id INTEGER NULL,
    UNIQUE (space_id, key),
    UNIQUE (space_id, id),
    FOREIGN KEY (space_id) REFERENCES plan_space(id),
    FOREIGN KEY (origin_topic_id) REFERENCES topic(id)
);

CREATE INDEX ix_topic_space_order
ON topic(space_id, sort_key);

CREATE TABLE topic_section (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    topic_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (
        role IN ('C_STATE', 'G_TOPIC', 'P_PROGRESS')
    ),
    focus_entry_id INTEGER NULL,
    created_at TEXT NOT NULL,
    UNIQUE (topic_id, role),
    UNIQUE (topic_id, id),
    FOREIGN KEY (topic_id) REFERENCES topic(id),
    FOREIGN KEY (focus_entry_id) REFERENCES entry(id) ON DELETE SET NULL
);

CREATE INDEX ix_topic_section_role
ON topic_section(role);

CREATE INDEX ix_topic_section_focus
ON topic_section(focus_entry_id);

CREATE TABLE entry (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    section_id INTEGER NOT NULL,
    parent_id INTEGER NULL,
    key TEXT NOT NULL,
    entry_type TEXT NOT NULL CHECK (
        entry_type IN ('note', 'task', 'argument', 'test')
    ),
    status TEXT NOT NULL CHECK (
        status IN ('open', 'active', 'blocked', 'done', 'cancelled')
    ),
    title TEXT NOT NULL,
    content_json TEXT NOT NULL CHECK (json_valid(content_json)),
    content_schema_version INTEGER NOT NULL DEFAULT 1
        CHECK (content_schema_version = 1),
    sort_key TEXT NOT NULL,
    created_revision INTEGER NOT NULL,
    updated_revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT NULL,
    origin_entry_id INTEGER NULL,
    UNIQUE (section_id, key),
    UNIQUE (section_id, id),
    FOREIGN KEY (section_id) REFERENCES topic_section(id),
    FOREIGN KEY (section_id, parent_id) REFERENCES entry(section_id, id)
        ON DELETE CASCADE,
    FOREIGN KEY (origin_entry_id) REFERENCES entry(id) ON DELETE SET NULL
);

CREATE INDEX ix_entry_section_order
ON entry(section_id, parent_id, sort_key);

CREATE INDEX ix_entry_type_status
ON entry(entry_type, status);

CREATE TABLE entry_extension (
    entry_id INTEGER NOT NULL,
    namespace TEXT NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_revision INTEGER NOT NULL,
    updated_revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entry_id, namespace),
    FOREIGN KEY (entry_id) REFERENCES entry(id) ON DELETE CASCADE
);

CREATE INDEX ix_entry_extension_namespace
ON entry_extension(namespace, entry_id);

CREATE TABLE entry_relation (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    from_entry_id INTEGER NOT NULL,
    to_entry_id INTEGER NOT NULL,
    relation_type TEXT NOT NULL CHECK (
        relation_type IN ('references', 'supports', 'contradicts', 'depends_on')
    ),
    created_at TEXT NOT NULL,
    UNIQUE (from_entry_id, to_entry_id, relation_type),
    FOREIGN KEY (from_entry_id) REFERENCES entry(id) ON DELETE CASCADE,
    FOREIGN KEY (to_entry_id) REFERENCES entry(id) ON DELETE CASCADE
);

CREATE INDEX ix_entry_relation_from
ON entry_relation(from_entry_id, relation_type);

CREATE INDEX ix_entry_relation_to
ON entry_relation(to_entry_id, relation_type);

CREATE TABLE change_event (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    event_sequence INTEGER NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT NULL CHECK (
        before_json IS NULL OR json_valid(before_json)
    ),
    after_json TEXT NULL CHECK (
        after_json IS NULL OR json_valid(after_json)
    ),
    request_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (space_id, revision, event_sequence),
    FOREIGN KEY (space_id) REFERENCES plan_space(id)
);

CREATE INDEX ix_change_event_revision
ON change_event(space_id, revision, event_sequence);

CREATE INDEX ix_change_event_entity
ON change_event(space_id, entity_type, entity_id);

CREATE TABLE snapshot (
    id INTEGER PRIMARY KEY,
    public_id TEXT NOT NULL UNIQUE,
    space_id INTEGER NOT NULL,
    stage_id INTEGER NULL,
    scope_type TEXT NOT NULL CHECK (
        scope_type IN ('space', 'stage', 'subtree', 'query')
    ),
    revision INTEGER NOT NULL,
    filters_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(filters_json)),
    format TEXT NOT NULL CHECK (format IN ('json', 'jsonl')),
    path TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    file_sha256 TEXT NULL,
    topic_count INTEGER NOT NULL DEFAULT 0,
    entry_count INTEGER NOT NULL,
    relation_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (space_id) REFERENCES plan_space(id),
    FOREIGN KEY (stage_id) REFERENCES stage(id)
);

CREATE INDEX ix_snapshot_space
ON snapshot(space_id, created_at);

CREATE TABLE request_receipt (
    request_id TEXT PRIMARY KEY,
    space_id INTEGER NULL,
    operation TEXT NOT NULL,
    revision INTEGER NOT NULL,
    response_json TEXT NOT NULL CHECK (json_valid(response_json)),
    created_at TEXT NOT NULL,
    FOREIGN KEY (space_id) REFERENCES plan_space(id)
);

CREATE TABLE workspace_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL CHECK (json_valid(value_json)),
    updated_at TEXT NOT NULL
);

CREATE TRIGGER trg_plan_space_key_immutable
BEFORE UPDATE OF key ON plan_space
WHEN NEW.key IS NOT OLD.key
BEGIN SELECT RAISE(ABORT, 'plan_space.key immutable'); END;

CREATE TRIGGER trg_stage_key_immutable
BEFORE UPDATE OF key ON stage
WHEN NEW.key IS NOT OLD.key
BEGIN SELECT RAISE(ABORT, 'stage.key immutable'); END;

CREATE TRIGGER trg_topic_key_immutable
BEFORE UPDATE OF key ON topic
WHEN NEW.key IS NOT OLD.key
BEGIN SELECT RAISE(ABORT, 'topic.key immutable'); END;

CREATE TRIGGER trg_entry_key_immutable
BEFORE UPDATE OF key ON entry
WHEN NEW.key IS NOT OLD.key
BEGIN SELECT RAISE(ABORT, 'entry.key immutable'); END;

PRAGMA user_version = 3;
