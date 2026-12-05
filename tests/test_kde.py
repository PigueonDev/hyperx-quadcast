from quadcast.kde import parse_kde_colors

SAMPLE = """
[General]
ColorScheme=BreezeDark

[Colors:Window]
BackgroundNormal=49,54,59
ForegroundNormal=252,252,252

[Colors:View]
BackgroundNormal=27,30,32
BackgroundAlternate=35,38,41
ForegroundNormal=252,252,252

[Colors:Button]
BackgroundNormal=49,54,59
ForegroundNormal=252,252,252

[Colors:Selection]
BackgroundNormal=61,174,233
ForegroundNormal=252,252,252
"""


def test_kdeglobals_colors_keep_their_names():
    colors = parse_kde_colors(SAMPLE)
    assert colors is not None
    assert colors["Window.BackgroundNormal"] == (49, 54, 59)
    assert colors["Selection.BackgroundNormal"] == (61, 174, 233)
    assert colors["View.BackgroundAlternate"] == (35, 38, 41)


def test_incomplete_scheme_is_ignored():
    assert parse_kde_colors("[Colors:Window]\nBackgroundNormal=1,2,3\n") is None
