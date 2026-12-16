"""Tables of the Automation module: one run of an agent and the tasks it prepared."""

AUTO_SCHEMA = """
CREATE TABLE IF NOT EXISTS auto_run (            -- one press of the agent button
    id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT NOT NULL, werks TEXT, day TEXT,
    actions INTEGER NOT NULL DEFAULT 0, infos INTEGER NOT NULL DEFAULT 0,
    usnam TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS auto_task (           -- a prepared task: ACTION (approve / reject) or INFO
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, agent TEXT NOT NULL,
    step TEXT NOT NULL,                          -- REQ / SRC / RFQ / PO / DLV / INV
    kind TEXT NOT NULL,                          -- ACTION / INFO
    what TEXT NOT NULL,                          -- fixed English text (translated on screen)
    obj TEXT, obj_text TEXT,                     -- material / vendor / document and its name
    value INTEGER NOT NULL DEFAULT 0,            -- cents (local currency)
    why TEXT,                                    -- fixed English reason
    facts TEXT,                                  -- JSON [[label, value], ...]
    payload TEXT,                                -- JSON, what approval executes
    tcode TEXT, tid TEXT,                        -- screen to look at the object
    status TEXT NOT NULL DEFAULT 'OPEN',         -- OPEN / DONE / REJECTED / FAILED / CLOSED
    result TEXT, decided_by TEXT, decided_ts TEXT);
CREATE INDEX IF NOT EXISTS ix_auto_task ON auto_task (agent, status);
"""


def install(conn):
    conn.executescript(AUTO_SCHEMA)
