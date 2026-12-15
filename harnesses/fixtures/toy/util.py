import os


def get_db_path():
    return os.environ.get("DB_PATH", "app.db")
