"""Reviewed offline alternatives for repeated briefs. No inference or generated dependencies."""
from app.schemas import CodeOutput, Documentation, Plan, Requirement, SourceFile

# Each workflow has a different selection rule, including how ties are handled.
WORKFLOWS = (
    ("Community vote", "vote", "most votes first", "(-r['score'], r['id'])"),
    ("Practice rotation", "practice", "least practiced first", "(r['score'], r['id'])"),
    ("Request queue", "complete", "oldest unfinished first", "(r['score'] > 0, r['id'])"),
    ("Discovery board", "visit", "least visited, newest first", "(r['score'], -r['id'])"),
)


def alternative(stage, context):
    if stage == "planning":
        number = context.get("brief_occurrence", 0)
        if not number:
            return None
        index = (number - 1) % len(WORKFLOWS)
    else:
        title = context["plan"]["title"]
        index = next((i for i, item in enumerate(WORKFLOWS) if title == item[0]), None)
        if index is None:
            return None
    title, action, order, sort_key = WORKFLOWS[index]
    if stage == "planning":
        return Plan(title=title, kind=context["kind"],
                    summary=(f"{title}: collect entries, {action} an entry, and see entries ordered by {order}. Original brief: " + context["idea"])[:4000],
                    design=f"JSON-backed {context['kind']} prototype with entry creation and a {action} action by ID.",
                    requirements=[Requirement(id="REQ-01", description="Save named entries.", acceptance="New entries persist with a stable ID."),
                                  Requirement(id="REQ-02", description=f"Record {action} and rank by {order}.", acceptance="Acting on an entry updates its counter and displayed order.")],
                    assumptions=["Offline example from a curated set; review its fit with the original brief."]).model_dump()
    if stage == "development":
        store = STORE.replace("SORT_KEY", sort_key).replace("NEXT_SCORE", "1" if action == "complete" else 'row["score"] + 1')
        ui = CLI if context["plan"]["kind"] == "cli" else WEB
        files = [SourceFile(path="entries.py", content=store),
                 SourceFile(path="app.py", content=ui.replace("TITLE", title).replace("ACTION", action).replace("ORDER_LABEL", order)),
                 SourceFile(path="tests/test_app.py", content=TESTS.replace("EXPECTED", str([1, 2] if index == 0 else [2, 1])))]
        return CodeOutput(files=files, requirement_ids=["REQ-01", "REQ-02"]).model_dump()
    usage = (f'Run python app.py --add "Example", then python app.py --{action} 1.'
             if context["plan"]["kind"] == "cli" else "Run python app.py and open http://127.0.0.1:8080. Use the add and action forms.")
    return Documentation(user_guide=f"# {title}\n{usage} Records appear in order: {order}.",
                         developer_guide="# Developer guide\nentries.py saves records to entries.json. app.py provides the interface. Run python -m pytest in the isolated sandbox. REQ-01 covers persistence and REQ-02 covers ranking.").model_dump()


STORE = '''import json
from pathlib import Path


def records(path):
    file = Path(path)
    rows = json.loads(file.read_text()) if file.exists() else []
    return sorted(rows, key=lambda r: SORT_KEY)


def update(path, name=None, entry_id=None):
    rows = records(path)
    if name is not None and name.strip():
        rows.append(dict(id=len(rows)+1, name=name.strip(), score=0))
    elif entry_id is not None:
        row = next((r for r in rows if r["id"] == int(entry_id)), None)
        if row is None:
            raise ValueError("Unknown entry")
        row["score"] = NEXT_SCORE
    else:
        raise ValueError("Enter a name")
    Path(path).write_text(json.dumps(rows))
'''
CLI = '''import argparse
from entries import records, update

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TITLE")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--add")
    group.add_argument("--ACTION", type=int)
    args = parser.parse_args()
    if args.add is not None or args.ACTION is not None:
        update("entries.json", args.add, args.ACTION)
    for row in records("entries.json"):
        print(row["id"], row["name"], row["score"])
'''
WEB = '''import html
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server
from entries import records, update


def application(env, respond):
    if env["REQUEST_METHOD"] == "POST":
        try:
            values = parse_qs(env["wsgi.input"].read(int(env.get("CONTENT_LENGTH") or 0)).decode())
            update("entries.json", values.get("name", [None])[0], values.get("id", [None])[0])
        except ValueError as exc:
            respond("400 Bad Request", [("Content-Type", "text/plain")])
            return [str(exc).encode()]
        respond("303 See Other", [("Location", "/")])
        return [b""]
    items = []
    for row in records("entries.json"):
        name = html.escape(row["name"])
        control = (f'<form method="post"><button name="id" value="{row["id"]}">ACTION</button></form>'
                   if "ACTION" != "complete" or not row["score"] else "<strong>Completed</strong>")
        items.append(f'<li><span>{name}</span> <small>Count: {row["score"]}</small> {control}</li>')
    listing = "<ol>" + "".join(items) + "</ol>" if items else "<p>No entries yet. Add the first one above.</p>"
    respond("200 OK", [("Content-Type", "text/html; charset=utf-8")])
    page = f"""<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>TITLE</title><style>body{{font:1rem/1.55 system-ui;color:#183140;background:#f1f6f5;margin:0}}
    main{{max-width:40rem;margin:2rem auto;background:white;padding:clamp(1rem,4vw,2rem)}}
    input,button{{font:inherit;padding:.5rem}}button{{background:#15574d;color:white;border:0;border-radius:.35rem}}
    li{{padding:.65rem 0;border-bottom:1px solid #ccdeda;overflow-wrap:anywhere}}li form{{display:inline}}</style>
    <main><h1>TITLE</h1><p>Entries are shown ORDER_LABEL.</p><form method="post">
    <label>Entry name <input maxlength="200" name="name" required></label> <button>Add entry</button></form>
    <h2>Entries</h2>{listing}</main></html>"""
    return [page.encode()]


if __name__ == "__main__":
    make_server("0.0.0.0", 8080, application).serve_forever()
'''
TESTS = '''from entries import update, records


def test_req_01_persistence(tmp_path):
    path = tmp_path / "records.json"
    update(path, "First")
    assert records(path) == [{"id": 1, "name": "First", "score": 0}]


def test_req_02_ranking(tmp_path):
    path = tmp_path / "records.json"
    update(path, "First")
    update(path, "Second")
    update(path, entry_id=1)
    assert next(r for r in records(path) if r["id"] == 1)["score"] == 1
    assert [r["id"] for r in records(path)] == EXPECTED
'''
