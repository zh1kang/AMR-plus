def by_customer(conn, customer):
    return conn.execute("SELECT id FROM orders WHERE customer = ?", (customer,)).fetchall()

def by_number(conn, number):
    return conn.execute("SELECT id FROM orders WHERE number = ?", (number,)).fetchone()
