"""Veritabanı bağlantısı: iş parçacığı güvenliği."""

from posta.db import connect


def test_ayni_sql_eszamanli_calisinca_hata_vermez():
    """Paylaşılan bağlantıda hazır ifade önbelleği kapalı olmalı: panel aynı anda aynı sorguyu (oturum denetimi) birkaç kez atar."""
    import threading

    conn = connect()
    conn.execute("CREATE TABLE t(a INTEGER, b TEXT)")
    conn.executemany("INSERT INTO t VALUES(?, ?)", [(i, "x") for i in range(20)])
    errors: list[str] = []

    def work():
        for _ in range(1500):
            try:
                conn.execute("SELECT a, b FROM t WHERE a=? AND b=?", (7, "x")).fetchone()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
