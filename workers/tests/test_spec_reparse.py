from aucs_workers.collectors import court_spec


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _Conn:
    """reparse 가 보내는 두 조회(명세서 원본 · 끝난 사건)에만 답하는 가짜."""

    def execute(self, sql, params=None):
        if "court_doc_raw" in sql:
            return _Rows([("끝남", "끝남-1", []), ("진행", "진행-1", [])])
        return _Rows([("끝남",)])

    def commit(self):
        pass


def test_reparse_skips_ended_cases(monkeypatch):
    saved = []
    monkeypatch.setattr(court_spec, "save_tenants", lambda c, t, w: saved.append(t["case_id"]) or 1)
    assert court_spec.reparse(_Conn()) == (1, 1)
    assert saved == ["진행"]
