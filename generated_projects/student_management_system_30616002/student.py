import json
import os

class Student:
    def __init__(self, student_id, name, age, grade, email):
        self.student_id = student_id
        self.name = name
        self.age = int(age)
        self.grade = grade
        self.email = email

    def to_dict(self):
        return {
            "student_id": self.student_id,
            "name": self.name,
            "age": self.age,
            "grade": self.grade,
            "email": self.email
        }

class StudentManager:
    def __init__(self, storage_file="students.json"):
        self.storage_file = storage_file
        self.students = []
        self.load_from_file()

    def load_from_file(self):
        if os.path.exists(self.storage_file):
            try:
                with open(self.storage_file, "r") as f:
                    data = json.load(f)
                    self.students = [
                        Student(
                            item["student_id"],
                            item["name"],
                            item["age"],
                            item["grade"],
                            item["email"]
                        )
                        for item in data
                    ]
            except json.JSONDecodeError:
                self.students = []
        else:
            self.students = []

    def save_to_file(self):
        data = [student.to_dict() for student in self.students]
        with open(self.storage_file, "w") as f:
            json.dump(data, f, indent=4)

    def add_student(self, student_id, name, age, grade, email):
        if any(s.student_id == student_id for s in self.students):
            raise ValueError(f"Student with ID {student_id} already exists.")
        new_student = Student(student_id, name, age, grade, email)
        self.students.append(new_student)
        self.save_to_file()
        return new_student

    def view_students(self):
        return self.students

    def search_student(self, query):
        query = query.lower()
        results = [
            s for s in self.students
            if query in s.student_id.lower() or query in s.name.lower()
        ]
        return results

    def delete_student(self, student_id):
        initial_count = len(self.students)
        self.students = [s for s in self.students if s.student_id != student_id]
        if len(self.students) < initial_count:
            self.save_to_file()
            return True
        return False
