import httpx
import pytest

from grounds.live import LiveBuses, Offline

ROW = {"VehicleID": 13, "RouteID": 72, "Longitude": -78.4980769, "Latitude": 38.0317698, "GroundSpeed": 12.6, "Seconds": 15}


def test_feed_is_shared_and_tidied():
    calls = []
    live = LiveBuses(lambda: calls.append(1) or [ROW, ROW | {"VehicleID": 14, "Seconds": 9000}])
    assert live.get() == live.get() == [{"id": 13, "route": "purple", "lon": -78.49808, "lat": 38.03177, "mph": 13, "seconds_old": 15}]
    assert len(calls) == 1


def test_says_so_when_the_tracker_is_down():
    def down():
        raise httpx.ConnectError("no")
    with pytest.raises(Offline):
        LiveBuses(down).get()
