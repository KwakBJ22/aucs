from datetime import date

from aucs_workers.extract import spec


def test_other_date_forms_become_dot_dates() -> None:
    words = [(0, 0, 0, 0, "2015/01/21.(2024/06/04)"), (0, 0, 0, 0, "2016년2월25일")]
    assert [w[4] for w in spec._dotted(words)] == ["2015.01.21.(2024.06.04.)", "2016.2.25."]


def test_fill_only_empty_dates() -> None:
    def row(move_in: date | None, fixed: date | None) -> dict[str, object]:
        return {
            "name": "갑",
            "deposit_krw": 1,
            "move_in_date": move_in,
            "fixed_date": fixed,
            "claim_date": None,
        }

    rows = [row(None, date(2020, 1, 1))]
    spec._fill_dates(rows, [row(date(2015, 1, 21), date(2099, 1, 1))])
    assert rows == [row(date(2015, 1, 21), date(2020, 1, 1))]
