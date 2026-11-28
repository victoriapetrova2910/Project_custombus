import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import Stop, User
from app.services.auth import get_current_user
from app.services.trips import moscow_now


@pytest.fixture
def api():
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated migrated PostgreSQL database")
    engine = create_engine(test_url)
    sessions = sessionmaker(bind=engine)

    def test_db():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, full_name="Test staff", role="admin")
    run_id = uuid4().hex
    with sessions() as session:
        stops = [Stop(id=10_000_000_000_000 + int(run_id[:10], 16) * 3 + i, name=f"Тест {run_id} {i}", latitude=55.57, longitude=37.42,
                      service_active=True) for i in range(3)]
        session.add_all(stops)
        session.flush()
        ids = [stop.id for stop in stops]
        session.commit()
    try:
        with TestClient(app) as client:
            yield client, ids, run_id
    finally:
        app.dependency_overrides.pop(get_db)
        app.dependency_overrides.pop(get_current_user)
        engine.dispose()


def create_trip(client, ids, start, seats=2):
    response = client.post("/api/v1/trips", json={
        "total_seats": seats,
        "stops": [
            {"stop_id": stop_id, "arrival_time": (start + timedelta(minutes=i * 10)).isoformat()}
            for i, stop_id in enumerate(ids)
        ],
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


def search_body(ids, departure, seats=1):
    return {
        "from_stop_id": ids[1], "to_stop_id": ids[2],
        "date": departure.date().isoformat(), "time": departure.strftime("%H:%M"),
        "seats_count": seats,
    }


def reserve(client, trip_id, ids, seats=1, user_id=100):
    return client.post("/api/v1/preorders", json={
        "user_id": user_id, "trip_id": trip_id, "seats_count": seats,
        "from_stop_id": ids[1], "to_stop_id": ids[2],
    })


def test_stop_search_detail_booking_payment_and_cancel(api):
    client, ids, run_id = api
    stops = client.get("/api/v1/stops", params={"q": run_id})
    assert stops.status_code == 200 and stops.json()["total"] == 3
    assert client.get(f"/api/v1/stops/{ids[1]}").json()["id"] == ids[1]
    assert client.options("/api/v1/preorders", headers={
        "Origin": "http://127.0.0.1:5173", "Access-Control-Request-Method": "POST"
    }).headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    start = (moscow_now() + timedelta(hours=2)).replace(second=0, microsecond=0)
    trip_id = create_trip(client, ids, start)
    trip_path = f"/api/v1/trips/{trip_id}"
    detail = client.get(trip_path).json()
    assert [row["stop"]["id"] for row in detail["stops"]] == ids
    listing = client.get("/api/v1/trips", params={"from_stop_id": ids[1], "to_stop_id": ids[2]})
    assert trip_id in [trip["id"] for trip in listing.json()]
    requested = start + timedelta(minutes=10)
    payload = search_body(ids, requested, 2)
    search_path = "/api/v1/preorders/search"
    result = client.post(search_path, json=payload)
    assert result.status_code == 200, result.text
    item = result.json()["items"][0]
    assert item["trip_id"] == trip_id and item["duration_minutes"] == 10
    assert Decimal(item["total_price"]) == 166
    assert client.post(search_path, json={**payload, "from_stop_id": ids[2], "to_stop_id": ids[1]}).json()["total"] == 0
    assert client.post(search_path, json={**payload, "seats_count": 3}).json()["total"] == 0
    assert client.post(search_path, json=search_body(ids, requested + timedelta(hours=4))).json()["total"] == 0

    booking = reserve(client, trip_id, ids, seats=2)
    assert booking.status_code == 201, booking.text
    order = booking.json()
    assert (order["from_stop_id"], order["to_stop_id"]) == tuple(ids[1:])
    assert order["departure_time"] == item["departure_time"]
    assert Decimal(order["total_price"]) == 166
    assert reserve(client, trip_id, ids).status_code == 409
    assert client.get(trip_path).json()["available_seats"] == 0

    payment_payload = {"preorder_id": order["id"]}
    assert client.post("/api/v1/payments", json={**payment_payload, "amount": 1}).status_code == 422
    payment = client.post("/api/v1/payments", json=payment_payload).json()
    assert payment["amount"] == 166
    assert client.post(f"/api/v1/payments/{payment['id']}/fail").json()["status"] == "failed"
    retry = client.post("/api/v1/payments", json=payment_payload).json()
    assert retry["id"] != payment["id"]
    assert client.post("/api/v1/payments", json=payment_payload).json()["id"] == retry["id"]
    assert client.post(f"/api/v1/payments/{retry['id']}/confirm").json()["status"] == "paid"
    order_path = f"/api/v1/preorders/{order['id']}"
    assert client.get(order_path).json()["status"] == "confirmed"
    assert order["id"] in [item["id"] for item in client.get("/api/v1/my/preorders", params={"user_id": 100}).json()]
    for _ in range(2):
        cancelled = client.post(order_path + "/cancel").json()
        assert cancelled["status"] == "cancelled"
        assert Decimal(cancelled["refund_amount"]) == 166
        assert client.get(trip_path).json()["available_seats"] == 2
    assert client.get(f"/api/v1/payments/{retry['id']}").json()["status"] == "refunded"


def test_booking_window_and_atomic_reservation(api):
    client, ids, _ = api
    now = moscow_now()
    too_soon = create_trip(client, ids, now + timedelta(minutes=10))
    too_late = create_trip(client, ids, now + timedelta(hours=49))
    assert reserve(client, too_soon, ids).status_code == 422
    assert reserve(client, too_late, ids).status_code == 422
    trip_id = create_trip(client, ids, now + timedelta(hours=1), seats=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda user: reserve(client, trip_id, ids, user_id=user).status_code, [1, 2]))
    assert sorted(statuses) == [201, 409]
    assert client.get(f"/api/v1/trips/{trip_id}").json()["available_seats"] == 0


def test_arrival_search_never_returns_late_trips(api):
    client, ids, _ = api
    start = (moscow_now() + timedelta(hours=3)).replace(second=0, microsecond=0)
    early_id = create_trip(client, ids, start)
    create_trip(client, ids, start + timedelta(minutes=3))
    target = start + timedelta(minutes=20)
    response = client.post("/api/v1/preorders/search", json={
        **search_body(ids, target), "time_mode": "arrival", "time_window_minutes": 10,
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested_departure"] is None
    assert body["requested_arrival"] == target.isoformat()
    assert [trip["trip_id"] for trip in body["items"]] == [early_id]


def test_dispatcher_persists_groups_assignment_boarding_and_analytics(api, monkeypatch):
    from app.api import dispatcher
    from app.models import Vehicle

    client, ids, run_id = api
    start = (moscow_now() + timedelta(hours=36)).replace(second=0, microsecond=0)
    trip_id = create_trip(client, ids, start, seats=30)
    competing_id = create_trip(client, ids, start + timedelta(minutes=1), seats=30)
    resource = app.dependency_overrides[get_db]()
    session = next(resource)
    try:
        bus = Vehicle(plate_number=run_id[:12], capacity=30)
        session.add(bus)
        session.commit()
        bus_id = bus.id
    finally:
        resource.close()

    orders = []
    for user in (200, 201, 202):
        booking = reserve(client, trip_id, ids, user_id=user)
        assert booking.status_code == 201, booking.text
        orders.append(booking.json()["id"])
    shift_path = "/api/v1/dispatcher/shift"
    plan_path = "/api/v1/dispatcher/plan"
    params = {"on_date": start.date().isoformat()}
    shift = client.get(shift_path, params=params).json()
    assert next(trip for trip in shift["trips"] if trip["id"] == trip_id)["groups"] == 1
    pickup_hour = (start + timedelta(minutes=10)).strftime("%H:00")
    assert next(point for point in shift["demand"] if point["hour"] == pickup_hour)["demand"] >= 3
    assert client.post(f"/api/v1/preorders/{orders[2]}/cancel").status_code == 200
    response = client.post(plan_path, params=params)
    assert response.status_code == 200, response.text
    assignments = {item["trip_id"]: item["vehicle_id"] for item in response.json()["assignments"]}
    assert assignments[trip_id] == bus_id
    assert assignments[competing_id] is None
    assert client.get(f"/api/v1/trips/{trip_id}").json()["vehicle_id"] == bus_id
    assert client.post(plan_path, params=params).status_code == 200
    for order_id in orders[:2]:
        payment = client.post("/api/v1/payments", json={"preorder_id": order_id}).json()
        assert client.post(f"/api/v1/payments/{payment['id']}/confirm").status_code == 200

    monkeypatch.setattr(dispatcher, "moscow_now", lambda: start)
    trip_path = f"/api/v1/dispatcher/trips/{trip_id}"
    response = client.post(trip_path + "/start")
    assert response.status_code == 200 and response.json()["actual_departure_time"] == start.isoformat()
    board_path = f"/api/v1/dispatcher/preorders/{orders[0]}/board"
    no_show_path = f"/api/v1/dispatcher/preorders/{orders[1]}/no-show"
    assert client.post(board_path).json()["boarded_at"] == start.isoformat()
    assert client.post(board_path).status_code == 409
    assert client.post(no_show_path).status_code == 409
    monkeypatch.setattr(dispatcher, "moscow_now", lambda: start + timedelta(minutes=22))
    assert client.post(no_show_path).json()["no_show_at"]
    assert client.post(trip_path + "/finish").json()["actual_arrival_time"]
    shift = client.get(shift_path, params=params).json()
    bookings = {booking["id"]: booking for booking in shift["bookings"] if booking["tripId"] == trip_id}
    assert [bookings[order_id]["status"] for order_id in orders] == ["boarded", "no_show", "cancelled"]
    assert bookings[orders[0]]["seats"] == 1
    assert "user_id" not in bookings[orders[0]]
    assert shift["kpi"]["completedTrips"] >= 1
    assert shift["kpi"]["noShowCount"] >= 1
    zone = next(zone for zone in shift["zones"] if zone["zone"] == "Без зоны")
    assert zone["actualPercent"] == 3


def test_shared_trip_reuses_seats_after_alighting(api):
    client, ids, _ = api
    start = (moscow_now() + timedelta(hours=2)).replace(second=0, microsecond=0)
    trip_id = create_trip(client, ids, start, seats=1)
    reservations = "/api/v1/preorders"
    first = client.post(reservations, json={
        "user_id": 101, "trip_id": trip_id, "seats_count": 1,
        "from_stop_id": ids[0], "to_stop_id": ids[1],
    })
    assert first.status_code == 201, first.text
    second_leg = search_body(ids, start + timedelta(minutes=10))
    assert client.post(reservations + "/search", json=second_leg).json()["items"][0]["available_seats"] == 1
    assert reserve(client, trip_id, ids, user_id=102).status_code == 201
    assert reserve(client, trip_id, ids, user_id=103).status_code == 409

    listing = client.get("/api/v1/trips", params={"from_stop_id": ids[1], "to_stop_id": ids[2]})
    assert not any(item["id"] == trip_id for item in listing.json())
    shift = client.get("/api/v1/dispatcher/shift", params={"on_date": start.date().isoformat()}).json()
    stops = next(trip for trip in shift["trips"] if trip["id"] == trip_id)["stops"]
    assert [(stop["boarding"], stop["alighting"], stop["availableAfterStop"]) for stop in stops] == [
        (1, 0, 0), (1, 1, 0), (0, 1, None),
    ]

    through_trip = client.post(reservations, json={
        "user_id": 103, "trip_id": trip_id, "seats_count": 1,
        "from_stop_id": ids[0], "to_stop_id": ids[2],
    })
    assert through_trip.status_code == 409

    assert client.post(f"{reservations}/{first.json()['id']}/cancel").status_code == 200
    assert client.get(f"/api/v1/trips/{trip_id}").json()["available_seats"] == 0
    first_leg = {**search_body(ids, start), "from_stop_id": ids[0], "to_stop_id": ids[1]}
    assert client.post(reservations + "/search", json=first_leg).json()["items"][0]["available_seats"] == 1
    assert client.post(reservations + "/search", json=second_leg).json()["total"] == 0
