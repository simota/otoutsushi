import json

import pytest

from otoutsushi.model import Project
from otoutsushi.storage import PLAYBACK, atomic_json, read_volume, save_volume


@pytest.fixture
def root(tmp_path):
    atomic_json(tmp_path / "project.json", Project(title="曲", duration_sec=30).model_dump())
    return tmp_path


def test_a_song_plays_at_full_volume_until_one_is_saved(root):
    assert read_volume(root) == 1
    assert save_volume(root, 0.4) == 0.4
    assert read_volume(root) == 0.4
    assert json.loads((root / PLAYBACK).read_text()) == {"volume": 0.4}


@pytest.mark.parametrize("content", ["", "[]", '{"volume": "0.5"}', '{"volume": 2}', '{"volume": true}'])
def test_an_unreadable_volume_is_full_volume(root, content):
    (root / PLAYBACK).write_text(content)
    assert read_volume(root) == 1


@pytest.mark.parametrize("value", [-0.1, 1.5, "0.5", None, True, float("nan")])
def test_refuses_a_volume_out_of_range(root, value):
    with pytest.raises(ValueError, match="音量"):
        save_volume(root, value)
    assert not (root / PLAYBACK).exists()


def test_refuses_a_folder_that_is_not_a_song(tmp_path):
    with pytest.raises(ValueError, match="曲が見つかりません"):
        save_volume(tmp_path, 0.5)
