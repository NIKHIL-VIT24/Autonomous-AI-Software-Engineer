import os
import pytest
from student import Student, StudentManager

@pytest.fixture
def temp_storage(tmp_path):
    return str(tmp_path / "test_students.json")

def test_student_initialization():
    student = Student("S001", "Alice", 20, "A", "alice@example.com")
    assert student.student_id == "S001"
    assert student.name == "Alice"
    assert student.age == 20
    assert student.grade == "A"
    assert student.email == "alice@example.com"

def test_student_to_dict():
    student = Student("S001", "Alice", 20, "A", "alice@example.com")
    d = student.to_dict()
    assert d == {
        "student_id": "S001",
        "name": "Alice",
        "age": 20,
        "grade": "A",
        "email": "alice@example.com"
    }

def test_manager_add_student(temp_storage):
    manager = StudentManager(storage_file=temp_storage)
    student = manager.add_student("S001", "Alice", 20, "A", "alice@example.com")
    assert len(manager.view_students()) == 1
    assert manager.view_students()[0].name == "Alice"

def test_manager_add_duplicate_student(temp_storage):
    manager = StudentManager(storage_file=temp_storage)
    manager.add_student("S001", "Alice", 20, "A", "alice@example.com")
    with pytest.raises(ValueError):
        manager.add_student("S001", "Bob", 22, "B", "bob@example.com")

def test_manager_search_student(temp_storage):
    manager = StudentManager(storage_file=temp_storage)
    manager.add_student("S001", "Alice Smith", 20, "A", "alice@example.com")
    manager.add_student("S002", "Bob Jones", 22, "B", "bob@example.com")
    
    results_by_id = manager.search_student("s001")
    assert len(results_by_id) == 1
    assert results_by_id[0].name == "Alice Smith"

    results_by_name = manager.search_student("jones")
    assert len(results_by_name) == 1
    assert results_by_name[0].student_id == "S002"

    results_none = manager.search_student("Charlie")
    assert len(results_none) == 0

def test_manager_delete_student(temp_storage):
    manager = StudentManager(storage_file=temp_storage)
    manager.add_student("S001", "Alice", 20, "A", "alice@example.com")
    
    deleted = manager.delete_student("S001")
    assert deleted is True
    assert len(manager.view_students()) == 0

def test_manager_delete_nonexistent_student(temp_storage):
    manager = StudentManager(storage_file=temp_storage)
    deleted = manager.delete_student("S999")
    assert deleted is False

def test_manager_persistence(temp_storage):
    manager1 = StudentManager(storage_file=temp_storage)
    manager1.add_student("S001", "Alice", 20, "A", "alice@example.com")
    
    manager2 = StudentManager(storage_file=temp_storage)
    assert len(manager2.view_students()) == 1
    assert manager2.view_students()[0].student_id == "S001"
