def lookup(conn, name):
    return conn.execute("SELECT id FROM accounts WHERE name = '" + name + "'").fetchall()

def by_id(conn, account_id):
    return conn.execute("SELECT name FROM accounts WHERE id = ?", (account_id,)).fetchone()
