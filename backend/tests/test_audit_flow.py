import os
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Preorder, Stop, Trip, User, Vehicle
from app.services import ride_planning as planning
from app.services.trips import moscow_now


@pytest.fixture
def system(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated migrated PostgreSQL required")
    engine = create_engine(url)
    assert engine.url.database.startswith("custombus_audit_"), "Use an isolated audit database"
    sessions = sessionmaker(bind=engine)
    with engine.begin() as conn:
        names = ", ".join('"' + table.name + '"' for table in reversed(Base.metadata.sorted_tables))
        conn.execute(text("TRUNCATE " + names + " RESTART IDENTITY CASCADE"))
    def database():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = database
    monkeypatch.setenv("AUTH_MODE", "demo")
    monkeypatch.setenv("PAYMENT_MODE", "mock")

    def roads(coords):
        from algorithm.grouping import Stop as GeoStop, haversine_m
        distances = [haversine_m(GeoStop("", a[1], a[0]), GeoStop("", b[1], b[0])) * 1.2
                     for a, b in zip(coords, coords[1:])]
        return {"code": "Ok", "routes": [{"distance": sum(distances),
                "legs": [{"distance": d} for d in distances],
                "geometry": {"type": "LineString", "coordinates": list(coords)}}],
                "waypoints": [{"location": list(c), "distance": 0} for c in coords]}
    monkeypatch.setattr(planning, "road_route", roads)
    with sessions() as db:
        db.add_all([Stop(id=i+1, name="Point " + str(i), latitude=55.57+i*.01, longitude=37.42,
                        zone="НАО", service_active=True) for i in range(4)])
        db.add_all([Vehicle(plate_number="TEST-"+str(i), model="Test", capacity=2, status="active")
                    for i in range(3)])
        db.commit()
    try:
        with TestClient(app) as client:
            yield client, sessions
    finally:
        app.dependency_overrides.pop(get_db)
        engine.dispose()


def login(client, phone="+70000000003"):
    challenge = client.post("/api/v1/auth/code", json={"phone": phone})
    assert challenge.status_code == 200, challenge.text
    result = client.post("/api/v1/auth/verify", json={
        "challenge_id": challenge.json()["challenge_id"], "code": "1234",
        "name": "Test", "consent": True,
    })
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["token"]}, result.json()["profile"]


def request(end=4, start=1, hours=4, seats=1):
    return {
        "origin": {"stop_id": start, "label": "A", "latitude": 55.57, "longitude": 37.42},
        "destination": {"stop_id": end, "label": "B", "latitude": 55.60, "longitude": 37.42},
        "departure_time": (moscow_now()+timedelta(hours=hours)).replace(second=0, microsecond=0).isoformat(),
        "mode": "scheduled", "seats_count": seats,
    }


def book(client, headers, payload):
    return client.post("/api/v1/rides", headers=headers,
                       json={**payload, "booking_key": str(uuid4())})


def test_server_login_permissions_and_revocation(system):
    client, _ = system
    assert client.get("/api/v1/dispatcher/shift").status_code == 401
    headers, user = login(client)
    assert user["role"] == "passenger"
    assert client.get("/api/v1/auth/me", headers=headers).json()["id"] == user["id"]
    assert client.get("/api/v1/dispatcher/shift", headers=headers).status_code == 403
    assert client.get("/api/v1/my/preorders?user_id=1", headers=headers).status_code == 403
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_wrong_code_attempts_and_consent(system):
    client, _ = system
    challenge = client.post("/api/v1/auth/code", json={"phone": "+70000000009"}).json()
    payload = {"challenge_id": challenge["challenge_id"], "code": "1234"}
    assert client.post("/api/v1/auth/verify", json=payload).status_code == 422
    for _ in range(5):
        assert client.post("/api/v1/auth/verify", json={**payload, "code": "9999"}).status_code == 401
    assert client.post("/api/v1/auth/verify", json={**payload, "consent": True}).status_code == 401


def test_booking_payment_cross_session_ticket_boarding_and_cancel(system, monkeypatch):
    client, sessions = system
    headers, user = login(client)
    payload = request()
    booking_key = str(uuid4())
    body = {**payload, "booking_key": booking_key}
    response = client.post("/api/v1/rides", headers=headers, json=body)
    assert response.status_code == 201, response.text
    order = response.json()
    assert client.post("/api/v1/rides", headers=headers, json=body).json()["id"] == order["id"]
    other, _ = login(client, "+70000000004")
    assert client.get("/api/v1/preorders/"+str(order["id"]), headers=other).status_code == 403
    payment = client.post("/api/v1/payments", headers=headers, json={"preorder_id": order["id"]}).json()
    assert client.post("/api/v1/payments/"+str(payment["id"])+"/confirm", headers=other).status_code == 403
    assert client.post("/api/v1/payments/"+str(payment["id"])+"/confirm", headers=headers).status_code == 200
    # A separate HTTP session uses the same server identity and retrieves the same ticket.
    with TestClient(app) as another_device:
        second_session, same_user = login(another_device)
        assert same_user["id"] == user["id"]
        trips = another_device.get("/api/v1/my/preorders", headers=second_session).json()
    assert trips[0]["ticket_code"].startswith("POPUTI-")
    ticket = trips[0]["ticket_code"]
    with sessions() as db:
        assert db.get(User, user["id"]).consent_at
        trip = db.get(Trip, order["trip_id"])
        trip.status = "in_progress"
        trip.actual_departure_time = trip.departure_time
        db.commit()
    staff, _ = login(client, "+70000000002")
    assert client.post("/api/v1/dispatcher/tickets/board", headers=headers, json={"code": ticket}).status_code == 403
    assert client.post("/api/v1/dispatcher/tickets/board", headers=staff, json={"code": ticket}).status_code == 200
    assert client.post("/api/v1/dispatcher/tickets/board", headers=staff, json={"code": ticket}).status_code == 409
    assert client.post("/api/v1/preorders/"+str(order["id"])+"/cancel", headers=headers).status_code == 409


def test_poputnye_different_destinations_preserve_promised_times(system):
    client, sessions = system
    headers, _ = login(client)
    first = book(client, headers, request()).json()
    original = client.get("/api/v1/trips/"+str(first["trip_id"]), headers=headers).json()
    second_payload = request(end=3)
    quote = client.post("/api/v1/rides/quote", json=second_payload)
    assert quote.status_code == 200, quote.text
    assert quote.json()["shared"] is True
    second = book(client, headers, second_payload)
    assert second.status_code == 201, second.text
    assert second.json()["trip_id"] == first["trip_id"]
    detail = client.get("/api/v1/trips/"+str(first["trip_id"]), headers=headers).json()
    before = {s["stop"]["id"]: s["departure_time"] for s in original["stops"]}
    after = {s["stop"]["id"]: s["departure_time"] for s in detail["stops"]}
    assert all(after[key] == value for key, value in before.items())
    assert [s["stop"]["id"] for s in detail["stops"]] == [1, 3, 4]
    assert detail["available_seats"] == 0
    with sessions() as db:
        assert db.get(Trip, first["trip_id"]).booking_groups == [[first["id"], second.json()["id"]]]


def test_no_transport_opposite_direction_and_cancellation_release(system):
    client, sessions = system
    headers, _ = login(client)
    first = book(client, headers, request(seats=2)).json()
    backwards = book(client, headers, request(start=4, end=1, seats=2))
    assert backwards.status_code == 201, backwards.text
    assert backwards.json()["trip_id"] != first["trip_id"]
    third = book(client, headers, request(start=2, end=4, seats=2))
    assert third.status_code == 201, third.text
    assert book(client, headers, request()).status_code == 409
    cancel = client.post("/api/v1/preorders/"+str(first["id"])+"/cancel", headers=headers,
                         json={"reason": "Изменились планы"})
    assert cancel.status_code == 200, cancel.text
    with sessions() as db:
        assert db.get(Trip, first["trip_id"]).status == "cancelled"
        assert db.get(Preorder, first["id"]).cancellation_reason == "Изменились планы"
    assert book(client, headers, request()).status_code == 201


def test_zone_time_and_road_failure(system, monkeypatch):
    client, _ = system
    payload = request()
    outside = {**payload, "origin": {"label": "Outside", "latitude": 60, "longitude": 30}}
    assert client.post("/api/v1/rides/quote", json=outside).status_code == 422
    assert client.post("/api/v1/rides/quote", json=request(hours=49)).status_code == 422
    assert client.post("/api/v1/rides/quote", json=request(hours=0)).status_code == 422
    from fastapi import HTTPException
    def failure(_):
        raise HTTPException(503, "Road unavailable")
    monkeypatch.setattr(planning, "road_route", failure)
    assert client.post("/api/v1/rides/quote", json=payload).status_code == 503


def test_one_hundred_requests_keep_capacity_and_vehicle_schedule(system):
    client, sessions = system
    headers, _ = login(client)
    results = [book(client, headers, request()) for _ in range(100)]
    assert sum(r.status_code == 201 for r in results) == 6
    assert all(r.status_code in (201, 409) for r in results)
    with sessions() as db:
        trips = db.scalars(select(Trip)).all()
        assert len(trips) == 3
        assert len({t.vehicle_id for t in trips}) == 3
        assert all(t.available_seats == 0 for t in trips)


def test_concurrent_poputnye_bookings_do_not_overbook(system):
    from concurrent.futures import ThreadPoolExecutor
    client, sessions = system
    headers, _ = login(client)
    payload = request()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: book(client, headers, payload), range(12)))
    assert sum(response.status_code == 201 for response in results) == 6
    assert all(response.status_code in (201, 409) for response in results)
    with sessions() as db:
        assert all(trip.available_seats == 0 for trip in db.scalars(select(Trip)).all())


def test_custom_road_points_remain_stable_after_second_booking(system, monkeypatch):
    client, _ = system
    monkeypatch.setattr(planning, "zone_for", lambda lon, lat: "НАО")
    headers, _ = login(client)
    payload = request()
    payload["origin"].pop("stop_id")
    payload["destination"].pop("stop_id")
    first = book(client, headers, payload)
    assert first.status_code == 201, first.text
    first = first.json()
    before = client.get("/api/v1/trips/"+str(first["trip_id"]), headers=headers).json()
    again = book(client, headers, payload)
    assert again.status_code == 201, again.text
    assert again.json()["trip_id"] == first["trip_id"]
    after = client.get("/api/v1/trips/"+str(first["trip_id"]), headers=headers).json()
    assert [s["stop"]["id"] for s in before["stops"]] == [s["stop"]["id"] for s in after["stops"]]
    assert all(s["stop"]["id"] < -10 for s in after["stops"])


def test_dispatcher_vehicle_assignment_and_passenger_access(system):
    client, sessions = system
    passenger, _ = login(client)
    order = book(client, passenger, request(seats=2)).json()
    staff, _ = login(client, "+70000000002")
    path = "/api/v1/dispatcher/vehicles?trip_id=" + str(order["trip_id"])
    assert client.get(path, headers=passenger).status_code == 403
    options = client.get(path, headers=staff)
    assert options.status_code == 200, options.text
    with sessions() as db:
        old_vehicle = db.get(Trip, order["trip_id"]).vehicle_id
    new_vehicle = next(v["id"] for v in options.json() if v["available"] and v["id"] != old_vehicle)
    assigned = client.post("/api/v1/dispatcher/assign", headers=staff,
                           json={"trip_id": order["trip_id"], "vehicle_id": new_vehicle})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["vehicle_id"] == new_vehicle
    assert assigned.json()["available_seats"] == 0
    day = order["departure_time"][:10]
    shift = client.get("/api/v1/dispatcher/shift?on_date="+day, headers=staff).json()
    assert len(shift["trips"]) == 1 and len(shift["bookings"]) == 1
    assert shift["kpi"]["totalPreorders"] == 1


def test_arrival_deadline_and_shared_now_requests(system):
    client, _ = system
    passenger, _ = login(client)
    payload = request()
    payload["time_mode"] = "arrival"
    order = book(client, passenger, payload)
    assert order.status_code == 201, order.text
    assert order.json()["arrival_time"] <= payload["departure_time"]
    now_payload = {**request(), "mode": "now"}
    first = book(client, passenger, now_payload)
    assert first.status_code == 201, first.text
    second = book(client, passenger, now_payload)
    assert second.status_code == 201, second.text
    assert first.json()["trip_id"] == second.json()["trip_id"]


def test_custom_addresses_are_not_a_public_stop_catalog(system, monkeypatch):
    client, _ = system
    monkeypatch.setattr(planning, "zone_for", lambda lon, lat: "НАО")
    headers, _ = login(client)
    payload = request()
    payload["origin"].pop("stop_id")
    payload["destination"].pop("stop_id")
    order = book(client, headers, payload).json()
    trip_path = "/api/v1/trips/"+str(order["trip_id"])
    assert client.get(trip_path).status_code == 401
    another, _ = login(client, "+70000000004")
    assert client.get(trip_path, headers=another).status_code == 403
    assert client.get(trip_path, headers=headers).status_code == 200
    assert client.get("/api/v1/stops/"+str(order["from_stop_id"])).status_code == 404
    assert all(stop["id"] > 0 for stop in client.get("/api/v1/stops").json()["items"])
    assert not any(trip["id"] == order["trip_id"] for trip in client.get("/api/v1/trips").json())
