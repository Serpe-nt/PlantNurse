"""Flow states (aiogram FSM). Each flow's step is its state; its data lives in the flow storage."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class AddStates(StatesGroup):
    busy = State()  # photos are being stored and identified
    pick = State()  # more than three photos: the member picks up to three
    cands = State()  # candidates, or the identification failed
    typing = State()  # waiting for a typed name
    room = State()  # choose the room
    done = State()  # the plant exists and its facts were asked: the result screen


class IntakeStates(StatesGroup):
    asking = State()  # a multi-step answer is under way (pot, spot, height)
    typing = State()  # waiting for a typed number: a height, a pot size, a plant height or width


class CareStates(StatesGroup):
    when = State()  # which kind was chosen; when did it happen
    result = State()  # pest check: what was found


class TriageStates(StatesGroup):
    symptoms = State()  # toggles
    reading = State()  # the soil check
    photo = State()  # optional extra photo
    busy = State()  # diagnosis is running


class EditStates(StatesGroup):
    move = State()  # choosing the new room
    rename = State()
    species = State()
    purge_one = State()
    purge_two = State()


# The screens a state group belongs to: a state whose live screen is elsewhere is stale.
GROUP_SCREENS: dict[str, frozenset[str]] = {
    "AddStates": frozenset({"add_plant"}),
    "IntakeStates": frozenset({"intake_question"}),
    "CareStates": frozenset({"log_care"}),
    "TriageStates": frozenset({"triage"}),
    "EditStates": frozenset({"edit_plant"}),
}
