"""SQLite learning archive shared by an Agent and its local workbench."""

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys


APP_ID = 0x4B41494B
SCHEMA_VERSION = 1
BEIJING = timezone(timedelta(hours=8))
SCHEMA = (
    """CREATE TABLE state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        revision INTEGER NOT NULL,
        cursor TEXT NOT NULL,
        profile TEXT NOT NULL
    )""",
    "INSERT INTO state VALUES (1, 0, 'null', '{}')",
    """CREATE TABLE events (
        id TEXT PRIMARY KEY,
        revision INTEGER NOT NULL UNIQUE,
        lesson_id TEXT,
        kind TEXT NOT NULL,
        day TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        body TEXT NOT NULL,
        request TEXT NOT NULL
    )""",
    "CREATE INDEX events_by_day ON events (day, revision)",
    "CREATE INDEX events_by_lesson ON events (lesson_id, revision)",
    """CREATE TABLE review_items (
        id TEXT PRIMARY KEY,
        due TEXT NOT NULL,
        item TEXT NOT NULL
    )""",
    "CREATE INDEX reviews_by_due ON review_items (due, id)",
)


class StoreError(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def parse_document(source):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise StoreError("invalid_input", f"Duplicate JSON field: {key}")
            result[key] = value
        return result

    try:
        return json.loads(source, object_pairs_hook=unique_keys)
    except RecursionError:
        raise StoreError("invalid_input", "JSON is nested too deeply.") from None


def iso_day(value):
    if not isinstance(value, str):
        raise StoreError("invalid_input", "Dates must use YYYY-MM-DD.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise StoreError("invalid_input", "Dates must use YYYY-MM-DD.") from None
    if parsed.isoformat() != value:
        raise StoreError("invalid_input", "Dates must use YYYY-MM-DD.")
    return value


def review_item_view(item_id, due, item):
    """Normalise a review_items row; id/due columns are authoritative.

    Legacy rows may hold a non-object JSON payload or omit id/due inside
    the payload; the row still represents a due item and must not crash
    or silently disappear from the merged schedule.
    """
    try:
        parsed = json.loads(item)
    except (ValueError, TypeError):
        parsed = None
    view = dict(parsed) if isinstance(parsed, dict) else {"legacyPayload": parsed}
    view["id"] = item_id
    view["due"] = due
    return view


def nonempty_string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise StoreError("invalid_input", f"{field} must be a nonempty string.")
    return value


def check_keys(value, allowed, field):
    if not isinstance(value, dict) or value.keys() - allowed:
        raise StoreError("invalid_input", f"Invalid fields in {field}.")


def connect(path, *, writable=False):
    if not path.is_file():
        raise StoreError("missing_archive", "Create or locate the archive before using it.")
    mode = "rw" if writable else "ro"
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=5)
    try:
        if conn.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
            raise StoreError("wrong_archive", "This database does not belong to KAIKOU.")
        if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise StoreError("schema_version", "This archive needs a compatible KAIKOU version.")
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.DatabaseError:
        conn.close()
        raise StoreError("wrong_archive", "This database does not belong to KAIKOU.") from None
    except BaseException:
        conn.close()
        raise


def init(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        app_id = conn.execute("PRAGMA application_id").fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if app_id == APP_ID:
            if version != SCHEMA_VERSION:
                raise StoreError("schema_version", "This archive needs a compatible KAIKOU version.")
        elif app_id or version or conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise StoreError("wrong_archive", "Choose a new path or an existing KAIKOU archive.")
        else:
            for instruction in SCHEMA:
                conn.execute(instruction)
            conn.execute(f"PRAGMA application_id = {APP_ID}")
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
        return get_status(conn)


def get_status(conn):
    row = conn.execute("SELECT revision, cursor, profile FROM state WHERE id = 1").fetchone()
    if row is None:
        raise StoreError("corrupt_archive", "The archive has no state record.")
    return {
        "revision": row[0],
        "cursor": json.loads(row[1]),
        "profile": json.loads(row[2]),
        "schema_version": SCHEMA_VERSION,
    }


def validate_request(request):
    check_keys(request, {"expected_revision", "event", "cursor", "profile", "review_updates"}, "commit")
    revision = request.get("expected_revision")
    if type(revision) is not int or revision < 0:
        raise StoreError("invalid_input", "expected_revision must be a nonnegative integer.")
    event = request.get("event")
    check_keys(event, {"id", "lesson_id", "kind", "day", "body"}, "event")
    nonempty_string(event.get("id"), "event.id")
    kind = nonempty_string(event.get("kind"), "event.kind")
    if event.get("lesson_id") is not None:
        nonempty_string(event["lesson_id"], "event.lesson_id")
    if "day" in event:
        iso_day(event["day"])
    body = event.get("body")
    if not isinstance(body, dict):
        raise StoreError("invalid_input", "event.body must be an object.")
    if kind == "question":
        nonempty_string(body.get("prompt"), "event.body.prompt")
    if kind == "answer":
        nonempty_string(body.get("answer"), "event.body.answer")
        nonempty_string(body.get("question_id"), "event.body.question_id")
    cursor = request.get("cursor")
    if cursor is not None:
        if not isinstance(cursor, dict):
            raise StoreError("invalid_input", "cursor must be an object or null.")
        nonempty_string(cursor.get("stage"), "cursor.stage")
    if "profile" in request and not isinstance(request["profile"], dict):
        raise StoreError("invalid_input", "profile must be an object.")
    updates = request.get("review_updates", [])
    if not isinstance(updates, list):
        raise StoreError("invalid_input", "review_updates must be an array.")
    ids = set()
    for item in updates:
        if not isinstance(item, dict):
            raise StoreError("invalid_input", "Each review update must be an object.")
        item_id = nonempty_string(item.get("id"), "review item id")
        if item_id.startswith("adaptive:"):
            raise StoreError("invalid_input", "review item ids starting with 'adaptive:' are reserved.")
        if item_id in ids:
            raise StoreError("invalid_input", "A review item can appear only once per commit.")
        ids.add(item_id)
        iso_day(item.get("due"))
    return event


def verify_event_reference(conn, event_id, kind, lesson_id):
    event_id = nonempty_string(event_id, "event reference")
    row = conn.execute("SELECT kind, lesson_id, body FROM events WHERE id = ?", (event_id,)).fetchone()
    if row is None or row["kind"] != kind or row["lesson_id"] != lesson_id:
        raise StoreError("invalid_reference", f"Referenced {kind} is missing or belongs to another lesson.")
    return json.loads(row["body"])


def commit_event(conn, request, *, locked=False):
    event = validate_request(request)
    try:
        fingerprint = canonical({k: v for k, v in request.items() if k != "expected_revision"})
    except (RecursionError, ValueError, TypeError):
        raise StoreError("invalid_input", "Request is not valid JSON data.") from None
    lesson_id = event.get("lesson_id")

    if locked:
        conn.execute("SAVEPOINT kaikou_commit")
    else:
        conn.execute("BEGIN IMMEDIATE")
    try:
        state = get_status(conn)
        existing = conn.execute("SELECT revision, request FROM events WHERE id = ?", (event["id"],)).fetchone()
        if existing:
            if existing["request"] != fingerprint:
                raise StoreError("event_conflict", "This event ID already has different content.")
            if locked:
                conn.execute("RELEASE kaikou_commit")
            else:
                conn.rollback()
            return {"revision": state["revision"], "event_revision": existing["revision"], "reused": True}
        if state["revision"] != request["expected_revision"]:
            raise StoreError("revision_conflict", "Read the latest state before retrying.", revision=state["revision"])
        if event["kind"] == "answer":
            verify_event_reference(conn, event["body"]["question_id"], "question", lesson_id)

        now = datetime.now(BEIJING)
        revision = state["revision"] + 1
        conn.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (event["id"], revision, lesson_id, event["kind"], event.get("day", now.date().isoformat()),
             now.isoformat(timespec="seconds"), canonical(event["body"]), fingerprint),
        )
        if event["kind"] == "learning_evidence":
            from kaikou.scripts import evidence_store
            evidence_store.apply(conn, event, revision)
        cursor = request.get("cursor", state["cursor"])
        if cursor is not None:
            cursor_lesson = cursor.get("lesson_id")
            if cursor_lesson is not None:
                nonempty_string(cursor_lesson, "cursor.lesson_id")
            if "question_id" in cursor:
                verify_event_reference(conn, cursor["question_id"], "question", cursor_lesson)
            if "answer_id" in cursor:
                answer = verify_event_reference(conn, cursor["answer_id"], "answer", cursor_lesson)
                if "question_id" in cursor and answer["question_id"] != cursor["question_id"]:
                    raise StoreError("invalid_reference", "The cursor question and answer do not match.")
            if cursor["stage"] == "OUTPUT" and "question_id" not in cursor:
                raise StoreError("invalid_reference", "An OUTPUT cursor must reference the saved question.")
            if cursor["stage"] == "AWAITING_FEEDBACK" and "answer_id" not in cursor:
                raise StoreError("invalid_reference", "An AWAITING_FEEDBACK cursor must reference the saved answer.")
        profile = request.get("profile", state["profile"])
        conn.execute(
            "UPDATE state SET revision = ?, cursor = ?, profile = ? WHERE id = 1",
            (revision, canonical(cursor), canonical(profile)),
        )
        for item in request.get("review_updates", []):
            conn.execute(
                "INSERT INTO review_items VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET due = excluded.due, item = excluded.item",
                (item["id"], item["due"], canonical(item)),
            )
        if locked:
            conn.execute("RELEASE kaikou_commit")
        else:
            conn.commit()
        return {"revision": revision, "event_revision": revision, "reused": False}
    except BaseException:
        if locked:
            conn.execute("ROLLBACK TO kaikou_commit")
            conn.execute("RELEASE kaikou_commit")
        else:
            conn.rollback()
        raise


def public_event(row):
    return {**dict(row), "body": json.loads(row["body"])}


def history(conn, args):
    if type(args.after) is not int or not 0 <= args.after <= 2**63 - 1:
        raise StoreError("invalid_input", "history cursor out of range.")
    if type(args.limit) is not int or not 1 <= args.limit <= 500:
        raise StoreError("invalid_input", "history limit must be between 1 and 500.")
    day = iso_day(args.date) if args.date else None
    clauses = ["revision > ?"]
    values = [args.after]
    for column, value in (("day", day), ("lesson_id", args.lesson)):
        if value is not None:
            clauses.append(column + " = ?")
            values.append(value)
    sql = ("SELECT id, revision, lesson_id, kind, day, occurred_at, body FROM events WHERE "
           + " AND ".join(clauses) + " ORDER BY revision LIMIT ?")
    rows = conn.execute(sql, [*values, args.limit + 1]).fetchall()
    events = [public_event(row) for row in rows[:args.limit]]
    return {"events": events, "next_after": events[-1]["revision"] if len(rows) > args.limit else None}


def backup(conn, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(target)) as destination:
            conn.backup(destination)
            if destination.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise StoreError("backup_failed", "The backup did not pass the integrity check.")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return {"backup": str(target.resolve())}


def bounded_limit(value):
    limit = int(value)
    if not 1 <= limit <= 500:
        raise argparse.ArgumentTypeError("limit must be between 1 and 500")
    return limit


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("status")
    insights = commands.add_parser("insights")
    insights.add_argument("--graph-after", type=int, default=0)
    insights.add_argument("--graph-limit", type=bounded_limit, default=500)
    commands.add_parser("sync-reviews")
    fetch = commands.add_parser("event")
    fetch.add_argument("--id", required=True)
    write = commands.add_parser("commit")
    write.add_argument("--input", type=Path, help="Read this UTF-8 JSON file instead of standard input.")
    read = commands.add_parser("history")
    read.add_argument("--date")
    read.add_argument("--lesson")
    read.add_argument("--after", type=int, default=0)
    read.add_argument("--limit", type=bounded_limit, default=100)
    due = commands.add_parser("due")
    due.add_argument("--date", default=datetime.now(BEIJING).date().isoformat())
    due.add_argument("--limit", type=bounded_limit, default=100)
    save = commands.add_parser("backup")
    save.add_argument("--to", type=Path, required=True)
    args = parser.parse_args(arguments)

    try:
        if args.command == "init":
            result = init(args.db)
        else:
            with closing(connect(args.db, writable=args.command in ("commit", "sync-reviews"))) as conn:
                if args.command == "status":
                    result = get_status(conn)
                elif args.command == "insights":
                    from kaikou.scripts import evidence_store
                    conn.execute("BEGIN")
                    status = get_status(conn)
                    result = evidence_store.report(conn,(status["cursor"] or {}).get("stage","INPUT"),
                                                   datetime.now(BEIJING).date().isoformat(),
                                                   graph_after=args.graph_after,
                                                   graph_limit=args.graph_limit)
                    result["archiveRevision"] = status["revision"]
                elif args.command == "sync-reviews":
                    from kaikou.scripts import evidence_store
                    conn.execute("BEGIN IMMEDIATE")
                    result = {"syncedReviewItems": evidence_store.sync_review_schedule(conn)}
                    conn.commit()
                elif args.command == "commit":
                    source = args.input.read_bytes() if args.input else sys.stdin.buffer.read()
                    result = commit_event(conn, parse_document(source.decode("utf-8-sig")))
                elif args.command == "history":
                    result = history(conn, args)
                elif args.command == "event":
                    row = conn.execute(
                        "SELECT id, revision, lesson_id, kind, day, occurred_at, body FROM events WHERE id = ?",
                        (args.id,),
                    ).fetchone()
                    if row is None:
                        raise StoreError("missing_event", "The archive contains no event with this ID.")
                    result = {"event": public_event(row)}
                elif args.command == "due":
                    rows = conn.execute(
                        "SELECT id, due, item FROM review_items WHERE due <= ? ORDER BY due, id LIMIT ?",
                        (iso_day(args.date), args.limit),
                    )
                    result = {"items": [review_item_view(r[0], r[1], r[2]) for r in rows]}
                else:
                    result = backup(conn, args.to)
        output = {"ok": True, **result}
    except StoreError as error:
        output = {"ok": False, "code": error.code, "message": str(error), **error.details}
    except (ValueError, UnicodeError) as error:
        output = {"ok": False, "code": "invalid_input", "message": str(error)}
    except FileExistsError:
        output = {"ok": False, "code": "already_exists", "message": "Choose a new backup path."}
    except sqlite3.OperationalError as error:
        busy = getattr(error, "sqlite_errorcode", None) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}
        output = {"ok": False, "code": "busy" if busy else "storage_error", "message": str(error)}
    except (OSError, sqlite3.DatabaseError) as error:
        output = {"ok": False, "code": "storage_error", "message": str(error)}

    sys.stdout.buffer.write((canonical(output) + "\n").encode("utf-8"))
    return 0 if output["ok"] else 1


if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
