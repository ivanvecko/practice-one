"""The three list endpoints, through FastAPI's test client, against the invented catalog."""

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.api.app import AppDependencies, create_app
from mcu_guide.db.base import make_engine, make_session_factory
from tests.fakes.catalog import FALCON_POSTER, seed_catalog
from tests.fakes.http_api import not_called


def client(open_session: Callable[[], Session]) -> TestClient:
    deps = AppDependencies(run_turn=not_called, check_health=not_called, open_session=open_session)
    return TestClient(create_app(deps))


def test_titles_lists_mcu_titles_by_default(session_factory: sessionmaker[Session]) -> None:
    seed_catalog(session_factory)
    body = client(session_factory).get("/api/titles").json()
    assert (body["total"], body["offset"], body["limit"]) == (5, 0, 50)
    assert body["items"][0] == {
        "ref": "title:movie:1",
        "kind": "movie",
        "name": "Copper Falcon",
        "season": None,
        "release_date": "2008-05-02",
        "upcoming": False,
        "phase": 1,
        "continuity": "MCU",
        "is_mcu": True,
        "cover_url": "https://images.test/copper-falcon.jpg",
        "lead_image_url": FALCON_POSTER,
    }
    last = body["items"][-1]
    assert (last["name"], last["release_date"], last["upcoming"]) == ("Night Market", None, True)


def test_titles_filter_by_kind_and_page(session_factory: sessionmaker[Session]) -> None:
    seed_catalog(session_factory)
    http = client(session_factory)
    shows = http.get("/api/titles", params={"kind": "show"}).json()["items"]
    assert [(title["name"], title["season"]) for title in shows] == [
        ("Quiet Town", 1),
        ("Quiet Town", 2),
    ]
    window = http.get("/api/titles", params={"mcu_only": "false", "offset": 1, "limit": 2}).json()
    assert [title["ref"] for title in window["items"]] == ["title:movie:1", "title:movie:2"]
    assert window["total"] == 6


def test_characters_search_names_and_aliases(session_factory: sessionmaker[Session]) -> None:
    seed_catalog(session_factory)
    params = {"q": "falcon", "mcu_only": "false"}
    items = client(session_factory).get("/api/characters", params=params).json()["items"]
    assert [(c["ref"], c["continuity"]) for c in items] == [
        ("character:1", "MCU"),
        ("character:2", "Old Falcon Trilogy"),
    ]
    assert items[0]["alias"] == "Copper Falcon"
    assert items[0]["actors"] == ["Rowan Pike", "Ellis Thorne"]
    assert items[0]["image_url"] == "https://images.test/mira-vale.jpg"
    assert items[0]["variant"] is None


def test_actors_list_their_roles_and_title_counts(session_factory: sessionmaker[Session]) -> None:
    seed_catalog(session_factory)
    items = client(session_factory).get("/api/actors", params={"q": "casey"}).json()["items"]
    assert items == [
        {
            "name": "Casey Morrow",
            "title_count": 3,
            "characters": [
                {
                    "ref": "character:3",
                    "name": "Town Mayor",
                    "continuity": "MCU",
                    "is_mcu": True,
                    "recast": True,
                    "variant": None,
                },
                {
                    "ref": "character:2",
                    "name": "Mira Vale",
                    "continuity": "Old Falcon Trilogy",
                    "is_mcu": False,
                    "recast": False,
                    "variant": None,
                },
            ],
        }
    ]


def test_list_parameters_are_checked(session_factory: sessionmaker[Session]) -> None:
    bad = [
        ("/api/titles", {"limit": 101}),
        ("/api/titles", {"limit": 0}),
        ("/api/titles", {"offset": -1}),
        ("/api/titles", {"offset": 1_000_000_001}),
        ("/api/actors", {"offset": 10**19}),  # past Postgres's 64-bit OFFSET
        ("/api/titles", {"kind": "comic"}),
        ("/api/characters", {"q": "x" * 101}),
        ("/api/actors", {"q": "x" * 101}),
    ]
    http = client(session_factory)
    for path, params in bad:
        assert http.get(path, params=params).status_code == 422, (path, params)


def test_lists_answer_503_with_how_to_start_postgres_when_the_database_is_down() -> None:
    down = make_session_factory(make_engine("postgresql+psycopg://localhost:1/nothing"))
    http = client(down)
    for path in ["/api/titles", "/api/characters", "/api/actors"]:
        response = http.get(path)
        assert response.status_code == 503
        assert "brew services start postgresql@18" in response.json()["detail"]
