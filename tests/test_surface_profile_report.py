import pytest

from scripts.surface_profile_report import checkpoints, summarize_samples


def test_checkpoints_keep_nested_and_repeated_marks():
    log = "turnaround.refresh 1.010s\nwarning\ntiming.screening_total 2.0s\nturnaround.refresh 3s\n"
    assert checkpoints(log) == [
        {"name": "turnaround.refresh", "seconds": 1.01},
        {"name": "timing.screening_total", "seconds": 2.0},
        {"name": "turnaround.refresh", "seconds": 3.0},
    ]


@pytest.mark.parametrize("source", ["comparison.py", "path_map/inference/distance.py"])
def test_samples_distinguish_distance_sites_and_count_recursion_once(source):
    data = {
        "shared": {
            "frames": [
                {"file": r"D:\src\engine.py", "name": "predict", "line": 104},
                {"file": source, "name": "distance_prepared", "line": 95},
                {"file": "engine.py", "name": "predict", "line": 135},
                {"file": source, "name": "directed_prepared", "line": 60},
            ]
        },
        "profiles": [
            {"type": "sampled", "samples": [[0, 1, 3], [], [2, 1, 3]]},
            {"type": "sampled", "samples": [[2, 2, 1]]},
        ],
    }
    stats = summarize_samples(data)
    assert stats["samples"] == 3
    assert stats["inclusive"]["engine.py:predict"] == 3
    assert stats["distance_callers"] == {"engine.py:104:predict": 1, "engine.py:135:predict": 2}
    assert stats["leaf_lines"][f"{source}:60:directed_prepared"] == 2


def test_reject_empty_profile():
    with pytest.raises(ValueError, match="No stack samples"):
        summarize_samples({"shared": {"frames": []}, "profiles": []})
