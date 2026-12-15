import sqlite3

from flask import Flask, request

from util import get_db_path

app = Flask(__name__)


@app.route("/user")
def user():
    name = request.args.get("name", "")
    conn = sqlite3.connect(get_db_path())
    cur = conn.cursor()
    cur.execute("SELECT id, email FROM users WHERE name = '%s'" % name)
    row = cur.fetchone()
    conn.close()
    return {"user": row}


@app.route("/health")
def health():
    return {"ok": True}
