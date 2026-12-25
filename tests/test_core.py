from types import SimpleNamespace
from fastapi.testclient import TestClient

from app.main import app
from app.scorecard import compute_scorecard, score_prediction


def _ball(runs_batter=0, runs_extras=0, is_legal=True, is_wicket=False):
    return SimpleNamespace(
        runs_batter=runs_batter,
        runs_extras=runs_extras,
        is_legal=is_legal,
        is_wicket=is_wicket,
    )


def test_scorecard_legal_overs_and_extras():
    balls = [
        _ball(runs_batter=4, is_legal=True),
        _ball(runs_extras=1, is_legal=False),  # wide — should NOT increment overs
        _ball(runs_batter=6, is_legal=True),
        _ball(runs_batter=0, is_legal=True, is_wicket=True),
        _ball(runs_batter=1, is_legal=True),
        _ball(runs_batter=2, is_legal=True),
        _ball(runs_batter=0, is_legal=True),   # 6th legal ball -> 1.0 over
    ]
    sc = compute_scorecard(balls)
    assert sc["runs"] == 14
    assert sc["wickets"] == 1
    assert sc["overs"] == "1.0"
    assert sc["legal_balls"] == 6
    assert sc["run_rate"] == 14.0


def test_prediction_scoring():
    assert score_prediction("0-5", 3) == 10   # exact
    assert score_prediction("0-5", 8) == 3    # adjacent
    assert score_prediction("0-5", 14) == 0   # far
    assert score_prediction("6-10", 10) == 10
    assert score_prediction("11+", 15) == 10
    assert score_prediction("11+", 7) == 3


def test_health_and_admin_role_guard():
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}

        # Unauthenticated simulate -> 401
        res_unauth = client.post("/api/matches/demo/simulate")
        assert res_unauth.status_code == 401