from tactmon.core.alerts import AlertLevel, AlertThresholds, alert_level

TH = AlertThresholds()


def test_default_thresholds_long_tact():
    assert alert_level(60, 120, TH) is AlertLevel.OK
    assert alert_level(20, 120, TH) is AlertLevel.ORANGE
    assert alert_level(5.01, 120, TH) is AlertLevel.ORANGE
    assert alert_level(5, 120, TH) is AlertLevel.RED
    assert alert_level(0.1, 120, TH) is AlertLevel.RED
    assert alert_level(0, 120, TH) is AlertLevel.OVERDUE
    assert alert_level(-12, 120, TH) is AlertLevel.OVERDUE


def test_short_tact_caps_thresholds():
    # tact 30s -> orange = min(20, 12) = 12, red = min(5, 4.5) = 4.5
    assert TH.effective(30) == (12.0, 4.5)
    assert alert_level(13, 30, TH) is AlertLevel.OK
    assert alert_level(12, 30, TH) is AlertLevel.ORANGE
    assert alert_level(4.5, 30, TH) is AlertLevel.RED
    # tact 10s: never red from the very start
    assert alert_level(10, 10, TH) is AlertLevel.OK


def test_custom_thresholds():
    th = AlertThresholds(orange_s=30, red_s=10)
    assert alert_level(25, 200, th) is AlertLevel.ORANGE
    assert alert_level(10, 200, th) is AlertLevel.RED
