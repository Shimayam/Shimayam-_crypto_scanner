import unittest

import Scanner_V4_6 as scanner


class ShadowAlignmentTests(unittest.TestCase):
    def test_two_of_three_bullish_core_conditions_on_both_timeframes_qualifies(self):
        one = {"bullish_core_alignment": 2, "bearish_core_alignment": 1}
        four = {"bullish_core_alignment": 3, "bearish_core_alignment": 0}
        self.assertEqual(scanner.shadow_alignment_direction(one, four), "LONG")

    def test_two_of_three_bearish_core_conditions_on_both_timeframes_qualifies(self):
        one = {"bullish_core_alignment": 0, "bearish_core_alignment": 2}
        four = {"bullish_core_alignment": 1, "bearish_core_alignment": 3}
        self.assertEqual(scanner.shadow_alignment_direction(one, four), "SHORT")

    def test_mixed_or_weak_alignment_is_rejected(self):
        one = {"bullish_core_alignment": 2, "bearish_core_alignment": 1}
        four = {"bullish_core_alignment": 1, "bearish_core_alignment": 2}
        self.assertIsNone(scanner.shadow_alignment_direction(one, four))


class MarketRegimeTests(unittest.TestCase):
    def test_strong_directional_market_is_trending(self):
        self.assertEqual(
            scanner.classify_market_regime(0.55, 0.30),
            "TRENDING",
        )

    def test_low_efficiency_and_compressed_emas_are_ranging(self):
        self.assertEqual(
            scanner.classify_market_regime(0.18, 0.08),
            "RANGING",
        )

    def test_mixed_conditions_are_transitional(self):
        self.assertEqual(
            scanner.classify_market_regime(0.30, 0.20),
            "TRANSITIONAL",
        )


class LiquiditySweepTests(unittest.TestCase):
    def test_valid_bullish_rejection_sweep(self):
        candle = {
            "open": 101.0,
            "high": 102.0,
            "low": 98.0,
            "close": 101.5,
        }
        self.assertTrue(
            scanner.is_quality_liquidity_sweep("LONG", candle, 2.0, True)
        )

    def test_weak_bullish_close_is_rejected(self):
        candle = {
            "open": 100.0,
            "high": 101.0,
            "low": 98.0,
            "close": 99.0,
        }
        self.assertFalse(
            scanner.is_quality_liquidity_sweep("LONG", candle, 2.0, True)
        )

    def test_valid_bearish_rejection_sweep(self):
        candle = {
            "open": 101.0,
            "high": 104.0,
            "low": 100.0,
            "close": 100.5,
        }
        self.assertTrue(
            scanner.is_quality_liquidity_sweep("SHORT", candle, 2.0, True)
        )

    def test_no_raw_sweep_cannot_be_confirmed(self):
        candle = {
            "open": 101.0,
            "high": 104.0,
            "low": 100.0,
            "close": 100.5,
        }
        self.assertFalse(
            scanner.is_quality_liquidity_sweep("SHORT", candle, 2.0, False)
        )


if __name__ == "__main__":
    unittest.main()
