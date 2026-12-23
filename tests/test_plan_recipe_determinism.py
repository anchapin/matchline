"""Determinism tests for the #1446 synthetic plan recipe generator.

Same seed must produce byte-identical ground truth and identical rendered
plan content: a failing fixture is only useful if it replays bit for bit.
Added by the supervisor at collection (the worker runs hit the step cap
before writing tests); the generator API itself is the worker's.
"""

import json

from synth.plan_recipe import plan_content, recipe_ground_truth, synthesize_recipe


def _gt_json(seed: int) -> str:
    return json.dumps(recipe_ground_truth(synthesize_recipe(seed)), sort_keys=True)


def test_same_seed_identical_ground_truth():
    for seed in (0, 1, 7, 19):
        assert _gt_json(seed) == _gt_json(seed)


def test_same_seed_identical_rendered_content():
    for seed in (0, 3, 12):
        recipe_a = synthesize_recipe(seed)
        recipe_b = synthesize_recipe(seed)
        assert plan_content(recipe_a.plan) == plan_content(recipe_b.plan)


def test_different_seeds_differ():
    assert _gt_json(0) != _gt_json(1)
