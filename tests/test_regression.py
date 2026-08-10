"""
tests/test_regression.py — Unit tests for RegressionDetector.

T25: Test no alert below threshold, alert above threshold,
insufficient window, ignoring None scores, and get_window().
"""

from evaluator.regression import RegressionDetector


class TestRegressionDetector:
    """Tests for RegressionDetector."""

    def test_insufficient_window_returns_none(self):
        """Test insufficient window (< 3 entries) returns None."""
        detector = RegressionDetector(window=10, threshold=0.10)
        
        # 0 entries
        assert detector.check("gpt-4o", 5.0) is None
        
        # 1 entry
        detector.update("gpt-4o", 9.0)
        assert detector.check("gpt-4o", 8.0) is None
        
        # 2 entries
        detector.update("gpt-4o", 9.0)
        assert detector.check("gpt-4o", 7.0) is None

    def test_no_alert_below_threshold(self):
        """Test no alert below threshold."""
        detector = RegressionDetector(window=10, threshold=0.10)
        
        # Add 3 entries (avg = 10.0)
        detector.update("gpt-4o", 10.0)
        detector.update("gpt-4o", 10.0)
        detector.update("gpt-4o", 10.0)
        
        # Check drop of 0.5 (5%), which is <= 10%
        alert = detector.check("gpt-4o", 9.5)
        assert alert is None

    def test_alert_fires_above_threshold(self):
        """Test alert fires above threshold."""
        detector = RegressionDetector(window=10, threshold=0.10)
        
        # Add 3 entries (avg = 10.0)
        detector.update("gpt-4o", 10.0)
        detector.update("gpt-4o", 10.0)
        detector.update("gpt-4o", 10.0)
        
        # Check drop of 2.0 (20%), which is > 10%
        alert = detector.check("gpt-4o", 8.0)
        
        assert alert is not None
        assert alert["model"] == "gpt-4o"
        assert alert["metric"] == "total_score"
        assert alert["window_avg"] == 10.0
        assert alert["current_val"] == 8.0
        assert alert["delta"] == 2.0
        assert alert["delta_pct"] == 20.0

    def test_none_score_ignored(self):
        """Test None score is ignored by update() and returns None from check()."""
        detector = RegressionDetector(window=10, threshold=0.10)
        
        detector.update("gpt-4o", 10.0)
        detector.update("gpt-4o", None)
        
        window = detector.get_window("gpt-4o")
        assert window == [10.0]  # None was ignored
        
        assert detector.check("gpt-4o", None) is None

    def test_get_window_returns_correct_history(self):
        """Test get_window() returns correct history up to maxlen."""
        detector = RegressionDetector(window=3, threshold=0.10)
        
        assert detector.get_window("gpt-4o") == []
        
        detector.update("gpt-4o", 1.0)
        detector.update("gpt-4o", 2.0)
        assert detector.get_window("gpt-4o") == [1.0, 2.0]
        
        detector.update("gpt-4o", 3.0)
        assert detector.get_window("gpt-4o") == [1.0, 2.0, 3.0]
        
        # Window size is 3, so this should push out the oldest value (1.0)
        detector.update("gpt-4o", 4.0)
        assert detector.get_window("gpt-4o") == [2.0, 3.0, 4.0]
