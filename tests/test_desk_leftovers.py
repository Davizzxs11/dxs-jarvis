"""What version 1.19.0 borrowed from Windows goes back."""

import pytest

from jarvis.utils.desk_leftovers import area_without_strip, taskbar_before

pytestmark = pytest.mark.unit
SCREEN = (0, 0, 1920, 1080)


@pytest.mark.parametrize("free, scale, area", [
    ((0, 54, 1920, 1032), 1.0, (0, 0, 1920, 1032)),
    ((0, 68, 1920, 1020), 1.25, (0, 0, 1920, 1020)),
    ((0, 0, 1920, 1032), 1.0, None),
    ((0, 48, 1920, 1080), 1.0, None),          # a taskbar the user keeps at the top
])
def test_only_the_strip_of_that_version_is_given_back(free, scale, area):
    assert area_without_strip(SCREEN, free, scale) == area


def test_the_taskbar_is_only_touched_when_it_was_changed(tmp_path):
    note = tmp_path / "barra-do-windows.json"
    assert taskbar_before(note) is None
    for text, before in (("true", True), ("false", False), ("{", False)):
        note.write_text(text, encoding="utf-8")
        assert taskbar_before(note) is before
