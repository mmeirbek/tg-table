import json

import pytest

from imports.validator import SCHEMA, validate_structure

GOOD_DAY = {
    "date": "2026-12-08",
    "class": "10A",
    "lessons": [
        {"lesson_number": 1, "start_time": "08:30", "end_time": "09:15", "subject": "Mathematics",
         "teacher": "John Smith", "room": "204"},
        {"lesson_number": 2, "start_time": "09:25", "end_time": "10:10", "subject": "Chemistry",
         "teacher": "Anna Lee", "room": 301},
    ],
    "replacements": [
        {"lesson_number": 2, "status": "replaced", "old_subject": "Chemistry", "new_subject": "Physics",
         "new_teacher": "Alex Brown", "new_room": "105"}
    ],
}


def check(obj):
    return validate_structure(json.dumps(obj).encode())


def with_changes(fn):
    day = json.loads(json.dumps(GOOD_DAY))
    fn(day)
    return check(day)


def test_example_from_the_spec_is_valid():
    report = check(GOOD_DAY)
    assert report.valid, report.errors
    assert report.bundle["schedules"][0]["lessons"][1]["room"] == "301"  # numbers become names


def test_batch_of_several_classes_is_valid():
    other = {**GOOD_DAY, "class": "10B", "replacements": []}
    assert check([GOOD_DAY, other]).valid
    assert check({"version": 1, "schedules": [GOOD_DAY, other]}).valid


def test_the_published_schema_is_itself_valid():
    from jsonschema import Draft202012Validator

    Draft202012Validator.check_schema(SCHEMA)
    Draft202012Validator(SCHEMA).validate(GOOD_DAY)
    Draft202012Validator(SCHEMA).validate([GOOD_DAY])


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d["lessons"][0].update(start_time="8:30"), "lessons[0].start_time: time must look like HH:MM"),
        (lambda d: d.update(date="2026-02-30"), "date: date must be a real date"),
        (lambda d: d["lessons"][0].pop("subject"), "lessons[0]: missing required field 'subject'"),
        (lambda d: d["lessons"][0].update(teacher_name="x"), "unknown field(s): 'teacher_name'"),
        (lambda d: d["lessons"][1].update(lesson_number=1), "lesson number 1 appears twice"),
        (lambda d: d["lessons"][0].update(end_time="08:00"), "must be before end_time"),
        (lambda d: d["lessons"][0].update(end_time="09:40"), "lessons 1 and 2 overlap"),
        (lambda d: d["replacements"][0].update(lesson_number=7), "there is no lesson 7"),
        (lambda d: d["replacements"][0].update(old_subject="Biology"), "old_subject is 'Biology' but lesson 2 is 'Chemistry'"),
        (lambda d: d["replacements"][0].update(status="moved"), 'must be one of "replaced", "cancelled"'),
        (lambda d: [d["replacements"][0].pop(k) for k in ("new_subject", "new_teacher", "new_room")],
         "needs at least one of new_subject"),
        (lambda d: d["replacements"][0].update(new_subject="Chemistry", new_teacher="Anna Lee", new_room="301"),
         "changes nothing"),
        (lambda d: d.pop("lessons") and d.pop("replacements"), "a day needs 'lessons', 'replacements' or both"),
        (lambda d: d["lessons"][0].update(lesson_number=0), "must be at least 1"),
    ],
)
def test_errors_are_specific_and_readable(change, expected):
    report = with_changes(change)
    assert not report.valid
    assert any(expected in e for e in report.errors), report.errors


def test_single_day_paths_have_no_internal_prefix():
    report = with_changes(lambda d: d["lessons"][0].update(start_time="25:00"))
    assert report.errors[0].startswith("lessons[0].start_time")


def test_batch_paths_say_which_day():
    bad = json.loads(json.dumps(GOOD_DAY))
    bad["lessons"][0]["start_time"] = "x"
    report = check([GOOD_DAY | {"class": "10B"}, bad])
    assert report.errors[0].startswith("schedules[1].lessons[0].start_time")


def test_same_class_and_date_twice_in_a_batch_is_an_error():
    report = check([GOOD_DAY, GOOD_DAY | {"class": "10a"}])
    assert any("already given in schedules[0]" in e for e in report.errors)


def test_broken_json_reports_line_and_column():
    report = validate_structure(b'{"date": "2026-12-08",\n "class": }')
    assert report.errors == ["invalid JSON at line 2, column 11: Expecting value"]


def test_not_utf8_is_reported():
    assert validate_structure("{}".encode("utf-16")).errors == ["the file is not UTF-8 text"]


def test_only_one_of_start_and_end_is_an_error():
    report = with_changes(lambda d: d["lessons"][0].pop("end_time"))
    assert any("give both start_time and end_time" in e for e in report.errors)
