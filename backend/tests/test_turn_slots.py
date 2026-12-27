"""Tests for askrag.api.turn_slots: the process-wide live-turn limit."""

import pytest

from askrag.api.turn_slots import TurnSlots


def test_acquires_up_to_capacity_then_refuses():
    slots = TurnSlots(2, per_visitor=1)
    assert slots.try_acquire("a") and slots.try_acquire("b")
    assert slots.full
    assert not slots.try_acquire("c")
    assert slots.in_use == 2


def test_one_visitor_cannot_take_the_slots_of_the_others():
    slots = TurnSlots(4, per_visitor=1)
    assert slots.try_acquire("a")
    assert slots.at_limit("a") and not slots.at_limit("b")
    assert not slots.try_acquire("a")
    assert slots.in_use == 1  # a refusal takes nothing
    assert slots.try_acquire("b")


def test_release_frees_the_slot_of_the_visitor_who_held_it():
    slots = TurnSlots(2, per_visitor=1)
    assert slots.try_acquire("a") and slots.try_acquire("b")
    slots.release("a")
    assert not slots.full
    assert slots.at_limit("b") and not slots.at_limit("a")
    assert slots.try_acquire("a")


def test_release_without_acquire_raises():
    slots = TurnSlots(2, per_visitor=1)
    assert slots.try_acquire("a")
    with pytest.raises(RuntimeError):
        slots.release("b")
