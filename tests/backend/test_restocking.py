"""
Tests for restocking order API endpoints and the demand fields they depend on.
"""
from datetime import datetime, timedelta

import pytest

import main  # server/ is added to sys.path by conftest.py


@pytest.fixture(autouse=True)
def clear_restocking_orders():
    """Restocking orders live in a module-level list shared by every test, so reset it
    before and after each test to keep tests independent of execution order."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


def get_forecasts(client):
    """Fetch demand forecasts keyed by SKU."""
    response = client.get("/api/demand")
    assert response.status_code == 200
    return {f["item_sku"]: f for f in response.json()}


def post_order(client, items, budget=1_000_000):
    return client.post("/api/restocking-orders", json={"items": items, "budget": budget})


class TestDemandCostFields:
    """The restocking feature relies on cost and lead time in the demand data."""

    def test_demand_includes_cost_and_lead_time(self, client):
        """Test that every demand forecast carries unit cost and lead time."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0


class TestRestockingOrderEndpoints:
    """Test suite for restocking order endpoints."""

    def test_create_restocking_order(self, client):
        """Test submitting a valid restocking order."""
        forecasts = get_forecasts(client)
        sku = "WDG-001"

        response = post_order(client, [{"sku": sku, "quantity": 10}], budget=5000)
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert order["budget"] == 5000
        assert len(order["items"]) == 1
        assert order["items"][0]["sku"] == sku
        assert order["items"][0]["name"] == forecasts[sku]["item_name"]
        assert order["items"][0]["quantity"] == 10

    def test_total_recomputed_from_server_prices(self, client):
        """Test that totals use server-side unit costs, not anything the client sends."""
        forecasts = get_forecasts(client)
        skus = ["WDG-001", "GSK-203"]
        items = [{"sku": sku, "quantity": 5} for sku in skus]

        response = post_order(client, items)
        assert response.status_code == 201

        order = response.json()
        expected_total = sum(5 * forecasts[sku]["unit_cost"] for sku in skus)
        assert abs(order["total_value"] - expected_total) < 0.01
        for line in order["items"]:
            assert line["unit_cost"] == forecasts[line["sku"]]["unit_cost"]

    def test_client_supplied_price_is_ignored(self, client):
        """Test that an extra unit_cost in the request body cannot lower the price."""
        forecasts = get_forecasts(client)
        response = client.post(
            "/api/restocking-orders",
            json={
                "items": [{"sku": "WDG-001", "quantity": 10, "unit_cost": 0.01}],
                "budget": 100000,
            },
        )
        assert response.status_code == 201
        order = response.json()
        assert order["items"][0]["unit_cost"] == forecasts["WDG-001"]["unit_cost"]
        assert abs(order["total_value"] - 10 * forecasts["WDG-001"]["unit_cost"]) < 0.01

    def test_lead_time_is_max_of_items(self, client):
        """Test that order lead time equals the slowest item and sets expected delivery."""
        forecasts = get_forecasts(client)
        skus = ["FLT-405", "MTR-304"]  # shortest and longest lead times in the demo data
        items = [{"sku": sku, "quantity": 1} for sku in skus]

        response = post_order(client, items)
        assert response.status_code == 201

        order = response.json()
        expected_lead = max(forecasts[sku]["lead_time_days"] for sku in skus)
        assert order["lead_time_days"] == expected_lead

        submitted = datetime.fromisoformat(order["submitted_at"])
        delivery = datetime.fromisoformat(order["expected_delivery"])
        assert delivery - submitted == timedelta(days=expected_lead)

    def test_order_exactly_at_budget_is_accepted(self, client):
        """Test that an order whose total equals the budget is not rejected by float rounding."""
        forecasts = get_forecasts(client)
        unit_cost = forecasts["WDG-001"]["unit_cost"]

        response = post_order(client, [{"sku": "WDG-001", "quantity": 3}], budget=3 * unit_cost)
        assert response.status_code == 201

    def test_order_over_budget_rejected(self, client):
        """Test that an order exceeding the budget is rejected."""
        response = post_order(client, [{"sku": "MTR-304", "quantity": 10}], budget=100)
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_empty_items_rejected(self, client):
        """Test that an order with no items is rejected."""
        response = post_order(client, [])
        assert response.status_code == 400
        assert "detail" in response.json()

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_rejected(self, client, quantity):
        """Test that zero or negative quantities are rejected."""
        response = post_order(client, [{"sku": "WDG-001", "quantity": quantity}])
        assert response.status_code == 400
        assert "quantity" in response.json()["detail"].lower()

    def test_unknown_sku_rejected(self, client):
        """Test that an unknown SKU is rejected."""
        response = post_order(client, [{"sku": "NOPE-999", "quantity": 1}])
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()

    def test_duplicate_sku_rejected(self, client):
        """Test that the same SKU on two lines is rejected."""
        items = [{"sku": "WDG-001", "quantity": 1}, {"sku": "WDG-001", "quantity": 2}]
        response = post_order(client, items)
        assert response.status_code == 400
        assert "duplicate" in response.json()["detail"].lower()

    def test_negative_budget_rejected(self, client):
        """Test that a negative budget is rejected."""
        response = post_order(client, [{"sku": "WDG-001", "quantity": 1}], budget=-1)
        assert response.status_code == 400

    def test_malformed_body_returns_validation_error(self, client):
        """Test that a body missing required fields fails Pydantic validation."""
        response = client.post("/api/restocking-orders", json={"items": [{"sku": "WDG-001"}]})
        assert response.status_code == 422

    def test_get_restocking_orders_empty(self, client):
        """Test listing when nothing has been submitted."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_get_restocking_orders_newest_first(self, client):
        """Test that submitted orders are listed newest first with unique order numbers."""
        first = post_order(client, [{"sku": "WDG-001", "quantity": 1}]).json()
        second = post_order(client, [{"sku": "GSK-203", "quantity": 1}]).json()

        response = client.get("/api/restocking-orders")
        assert response.status_code == 200

        data = response.json()
        assert [o["id"] for o in data] == [second["id"], first["id"]]
        assert first["order_number"] != second["order_number"]

    def test_get_restocking_order_structure(self, client):
        """Test that listed orders have the full expected structure and types."""
        post_order(client, [{"sku": "WDG-001", "quantity": 2}])

        order = client.get("/api/restocking-orders").json()[0]
        for field in [
            "id", "order_number", "items", "total_value", "budget",
            "submitted_at", "lead_time_days", "expected_delivery", "status",
        ]:
            assert field in order
        assert isinstance(order["lead_time_days"], int)
        assert isinstance(order["total_value"], (int, float))
        for item in order["items"]:
            for field in ["sku", "name", "quantity", "unit_cost", "lead_time_days"]:
                assert field in item
        # Dates must parse as ISO 8601
        datetime.fromisoformat(order["submitted_at"])
        datetime.fromisoformat(order["expected_delivery"])
