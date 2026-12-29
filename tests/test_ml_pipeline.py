import json
import http.client
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import numpy as np

from backend import ml_pipeline
from backend.server import Handler


class MetricAndSplitTests(unittest.TestCase):
    def test_regression_metrics_and_bias_convention(self):
        result = ml_pipeline.regression_metrics([1, 3, 5], [2, 2, 7])
        self.assertEqual(result["count"], 3)
        self.assertAlmostEqual(result["mae"], 4 / 3)
        self.assertAlmostEqual(result["rmse"], np.sqrt(2))
        self.assertAlmostEqual(result["bias"], 2 / 3)

    def test_splits_use_issue_time_and_keep_boundaries_chronological(self):
        times = ["2021-12-31T23:00:00Z", "2022-01-01T00:00:00Z", "2023-01-01T00:00:00Z"]
        groups = ml_pipeline.split_indices(times, "2021-12-31", "2022-12-31")
        self.assertEqual(groups["train"].tolist(), [0])
        self.assertEqual(groups["validation"].tolist(), [1])
        self.assertEqual(groups["test"].tolist(), [2])

    def test_predictions_reject_unevaluated_horizons(self):
        with self.assertRaisesRegex(ValueError, "[Ee]valuated current horizons"):
            ml_pipeline.predict_current({"latitude": 0, "longitude": 0, "u_ms": 0, "v_ms": 0,
                                         "issue_time": "2024-01-01T00:00:00Z", "horizon_hours": 18})
        with self.assertRaisesRegex(ValueError, "24-hour wave horizon"):
            ml_pipeline.predict_wave({"latitude": 0, "longitude": 0, "swh_m": 1,
                                      "issue_time": "2024-01-01T00:00:00Z", "horizon_hours": 48})


class PredictionApiTests(unittest.TestCase):
    def test_current_inference_response_shape(self):
        class Constant:
            def predict(self, x):
                return np.tile([0.3, 0.4], (len(x), 1))

        artifact = {"model_version": "test", "models": {"linear_regression": Constant(), "random_forest": Constant()}}
        with patch.object(ml_pipeline, "_load_model", return_value=artifact):
            response = ml_pipeline.predict_current({"latitude": 12, "longitude": 73, "u_ms": 0.1, "v_ms": 0.2,
                    "issue_time": "2024-01-01T00:00:00Z", "horizon_hours": "6"})
        self.assertEqual(response["valid_time"], "2024-01-01T06:00:00+00:00")
        self.assertAlmostEqual(response["models"]["random_forest"]["speed"], 0.5)
        self.assertIn("research predictions", response["input_notice"])

    def test_http_prediction_endpoint_returns_json(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            payload = json.dumps({"latitude": 0, "longitude": 0, "u_ms": 0, "v_ms": 0,
                                  "issue_time": "2024-01-01T00:00:00Z", "horizon_hours": 18}).encode()
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request("POST", "/api/ml/predict/current", body=payload, headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, 400)
            self.assertIn("Evaluated current horizons", body["error"])
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
