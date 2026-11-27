"""Verify local PostgreSQL connectivity for both ibclaw_db and lightrag_db."""

import os
import psycopg2


def test_db_connectivity():
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = int(os.getenv("POSTGRES_PORT", "5432"))
    user = os.getenv("POSTGRES_USER", "db")
    password = os.getenv("POSTGRES_PASSWORD", "resolutionbazaar2026")

    for dbname in ("ibclaw_db", "lightrag_db"):
        conn = psycopg2.connect(
            dbname=dbname,
            user=user,
            password=password,
            host=host,
            port=port,
            connect_timeout=5,
        )
        cur = conn.cursor()
        cur.execute("SELECT 1;")
        assert cur.fetchone()[0] == 1
        cur.close()
        conn.close()
        print(f"OK: Connected to {dbname} at {host}:{port}")


if __name__ == "__main__":
    test_db_connectivity()
