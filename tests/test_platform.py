import unittest
from unittest.mock import patch

from backend import alerts, forecasting, query_engine, repository


class QueryRoutingTests(unittest.TestCase):
    def test_historical_argo_query_stays_historical(self):
        parsed = query_engine.parse_query("Show historical temperature in the Arabian Sea at 100 m")
        self.assertEqual(parsed["intent"], "lookup")
        self.assertEqual(parsed["region"], "Arabian Sea")
        self.assertEqual(parsed["depth"], 100)

    def test_forecast_routes_and_extracts_coordinates_and_horizon(self):
        parsed = query_engine.parse_query("Forecast ocean current speed at latitude 12.5 longitude 72.8 for the next 48 hours")
        self.assertEqual(parsed["intent"], "currents")
        self.assertEqual(parsed["latitude"], 12.5)
        self.assertEqual(parsed["longitude"], 72.8)
        self.assertEqual(parsed["horizon_hours"], 48)

    def test_waves_and_unavailable_ml_are_separate_intents(self):
        self.assertEqual(query_engine.parse_query("What wave height is forecast for the next 24 hours?")["intent"], "waves")
        self.assertEqual(query_engine.parse_query("Predict temperature at 500 m using a validated model")["intent"], "predictions")

    def test_tsunami_routes_to_official_status(self):
        parsed = query_engine.parse_query("Are there active official tsunami warnings at latitude 37.8 longitude -122.4?")
        self.assertEqual(parsed["intent"], "tsunami")
        self.assertEqual(parsed["latitude"], 37.8)
        self.assertEqual(parsed["longitude"], -122.4)

    def test_hemisphere_suffix_and_iso_date_do_not_break_coordinates(self):
        parsed = query_engine.parse_query("Forecast ocean currents at latitude -22 S longitude -43 W next 12 hours")
        self.assertEqual(parsed["latitude"], -22)
        self.assertEqual(parsed["longitude"], -43)
        historical = query_engine.parse_query("Show temperature on 2026-09-22")
        self.assertIsNone(historical["latitude"])
        self.assertIsNone(historical["longitude"])


class ForecastCalculationTests(unittest.TestCase):
    def test_current_speed_and_direction_convention(self):
        speed, direction = forecasting.current_speed_direction(3, 4)
        self.assertEqual(speed, 5)
        self.assertAlmostEqual(direction, 36.86989765)
        self.assertEqual(forecasting.current_speed_direction(0, 0), (0, None))

    def test_invalid_location_and_horizon_are_rejected(self):
        with self.assertRaises(forecasting.ForecastError):
            forecasting.validate_request({"latitude": 91, "longitude": 0}, "waves")
        with self.assertRaises(forecasting.ForecastError):
            forecasting.validate_request({"latitude": 0, "longitude": 0, "horizon_hours": 241}, "currents")

    def test_depth_validation_is_product_bounded(self):
        with self.assertRaises(forecasting.ForecastError):
            forecasting.validate_request({"latitude": 0, "longitude": 0, "depth_m": 5200}, "currents")


class ObservationFilterTests(unittest.TestCase):
    def test_zero_coordinate_bounds_are_not_replaced_with_global_defaults(self):
        rows = repository.filter_observations({"min_lat": 0, "max_lat": 5, "min_lon": 0, "max_lon": 5})
        self.assertTrue(all(0 <= row["latitude"] <= 5 and 0 <= row["longitude"] <= 5 for row in rows))

    def test_date_line_crossing_bounds_and_invalid_numbers(self):
        rows = repository.filter_observations({"min_lon": 170, "max_lon": -170})
        self.assertTrue(all(row["longitude"] >= 170 or row["longitude"] <= -170 for row in rows))
        with self.assertRaises(ValueError):
            repository.filter_observations({"min_lat": "NaN"})


class AlertParsingTests(unittest.TestCase):
    def test_only_tsunami_advisories_and_warnings_are_returned(self):
        payload = {"features": [
            {"id": "https://alerts.test/1", "properties": {"event": "Tsunami Advisory", "sent": "2026-10-10T00:00:00Z"}},
            {"id": "https://alerts.test/2", "properties": {"event": "Earthquake Warning"}},
        ]}
        parsed = alerts.filter_tsunami_alerts(payload)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["event"], "Tsunami Advisory")

    def test_unexpected_official_service_failure_returns_unavailable(self):
        with patch.object(alerts, "_get_json", side_effect=RuntimeError("upstream disconnected")):
            result = alerts.status(37.8, -122.4, force=True)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("not an all-clear", result["message"])


if __name__ == "__main__":
    unittest.main()
