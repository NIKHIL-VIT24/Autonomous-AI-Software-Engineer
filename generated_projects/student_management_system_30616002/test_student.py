import os
import pytest
from student import StudentManager

@pytest.fixture
def temp_manager(tmp_path):
    test_file = tmp_path / "test_students.json"
    return StudentManager(storage_file=str(test_file))

def test_add_student(temp_manager):
    temp_manager.add_student("S001", "Alice Smith", 20, "A", "alice@example.com")
    students = temp_manager.view_students()
    assert len(students) == 1
    assert students[0].name == "Alice Smith"
    assert students[0].student_id == "S001"

def test_add_duplicate_student(temp_manager):
    temp_manager.add_student("S001", "Alice Smith", 20, "A", "alice@example.com")
    with pytest.raises(ValueError):
        temp_manager.add_student("S001", "Bob Jones", 22, "B", "bob@example.com")

def test_search_student(temp_manager):
    temp_manager.add_student("S001", "Alice Smith", 20, "A", "alice@example.com")
    temp_manager.add_student("S002", "Bob Johnson", 22, "B", "bob@example.com")
    
    results_by_name = temp_manager.search_student("Alice")
    assert len(results_by_name) == 1
    assert results_by_name[0].student_id == "S001"

    results_by_id = temp_manager.search_student("S002")
    assert len(results_by_id) == 1
    assert results_by_id[0].name == "Bob Johnson"

def test_delete_student(temp_manager):
    temp_manager.add_student("S001", "Alice Smith", 20, "A", "alice@example.com")
    assert len(temp_manager.view_students()) == 1
    
    deleted = temp_manager.delete_student("S001")
    assert deleted is True
    assert len(temp_manager.view_students()) == 0
    
    deleted_again = temp_manager.delete_student("S001")
    assert deleted_again is False
