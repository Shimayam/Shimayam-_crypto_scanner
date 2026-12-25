import unittest
from historical_backtest import simulate_signal

BASE = {
    "direction": "LONG",
    "entry_low": 99.0,
    "entry_high": 101.0,
    "stop_loss": 97.0,
    "tp1": 104.0,
    "tp2": 106.0,
}
T0 = 1_700_000_000_000

def candle(offset, high, low):
    return {"time": T0 + offset * 900_000, "high": high, "low": low}

class BacktestSimulationTests(unittest.TestCase):
    def test_tp2_after_entry(self):
        result = simulate_signal(BASE, [
            candle(1, 100.0, 99.5),
            candle(2, 106.5, 102.0),
        ], T0)
        self.assertEqual(result["outcome"], "TP2")
        self.assertEqual(result["r_multiple"], 2.5)

    def test_stop_before_tp1(self):
        result = simulate_signal(BASE, [
            candle(1, 100.0, 99.5),
            candle(2, 100.0, 96.5),
        ], T0)
        self.assertEqual(result["outcome"], "STOP_BEFORE_TP1")
        self.assertEqual(result["r_multiple"], -1.0)

    def test_entry_and_exit_same_candle_is_ambiguous(self):
        result = simulate_signal(BASE, [candle(1, 107.0, 96.0)], T0)
        self.assertEqual(result["outcome"], "AMBIGUOUS_ENTRY_CANDLE")
        self.assertIsNone(result["r_multiple"])

    def test_stop_and_target_same_later_candle_is_ambiguous(self):
        result = simulate_signal(BASE, [
            candle(1, 100.0, 99.5),
            candle(2, 107.0, 96.0),
        ], T0)
        self.assertEqual(result["outcome"], "AMBIGUOUS_STOP_TARGET_SAME_CANDLE")

    def test_recent_signal_is_not_misclassified_as_no_entry(self):
        result = simulate_signal(BASE, [], T0)
        self.assertEqual(result["outcome"], "RIGHT_CENSORED_ENTRY_WINDOW")

    def test_open_trade_without_full_observation_is_right_censored(self):
        result = simulate_signal(BASE, [candle(1, 100.0, 99.5)], T0)
        self.assertEqual(result["outcome"], "RIGHT_CENSORED_OPEN_POSITION")

if __name__ == "__main__":
    unittest.main()
