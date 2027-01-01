import pytest
from models import Student
from sms import StudentManagementSystem

def:
    pass

def test_student_validation():
    # Valid creation
    s = Student("S01", "Alice", 20, "alice@example.com", "Computer Science")
    assert s.student_id == "S01"
    assert s.name == "Alice"
    assert s.age == 20
    assert s.email == "alice@example.com"
    assert s.course == "Computer Science"

    # Invalid ID
    with pytest.raises(ValueError):
        Student("", "Alice", 20, "alice@example.com", "CS")

    # Invalid Age
    with pytest.raises(ValueError):
        Student("S01", "Alice", 4, "alice@example.com", "CS")
    with pytest.raises(ValueError):
        Student("S01", "Alice", 130, "alice@example.com", "CS")
    with pytest.raises(ValueError):
        Student("S01", "Alice", "invalid", "alice@example.com", "CS")

    # Invalid Email
    with pytest.raises(ValueError):
        Student("S01", "Alice", 20, "invalid-email", "CS")

def test_sms_add_and_view():
    sms = StudentManagementSystem()
    sms.add_student("S01", "Alice", 20, "alice@example.com", "Computer Science")
    
    student = sms.view_student("S01")
    assert student.name == "Alice"

    # Duplicate ID
    with pytest.raises(ValueError):
        sms.add_student("S01", "Bob", 22, "bob@example.com", "Math")

    # Non-existent view
    with pytest.raises(KeyError):
        sms.view_student("S99")

def test_sms_view_all():
    sms = StudentManagementSystem()
    assert len(sms.view_all_students()) == 0
    
    sms.add_student("S01", "Alice", 20, "alice@example.com", "CS")
    sms.add_student("S02", "Bob", 22, "bob@example.com", "Math")
    
    all_students = sms.view_all_students()
    assert len(all_students) == 2

def test_sms_update():
    sms = StudentManagementSystem()
    sms.add_student("S01", "Alice", 20, "alice@example.com", "CS")
    
    updated = sms.update_student("S01", name="Alicia", age=21)
    assert updated.name == "Alicia"
    assert updated.age == 21
    assert updated.email == "alice@example.com"

    # Update non-existent
    with pytest.raises(KeyError):
        sms.update_student("S99", name="Ghost")

def test_sms_delete():
    sms = StudentManagementSystem()
    sms.add_student("S01", "Alice", 20, "alice@example.com", "CS")
    
    assert sms.delete_student("S01") is True
    assert len(sms.view_all_students()) == 0

    # Delete non-existent
    with pytest.raises(KeyError):
        sms.delete_student("S01")
