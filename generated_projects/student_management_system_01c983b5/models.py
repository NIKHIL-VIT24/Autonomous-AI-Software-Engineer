import re

class Student:
    def __init__(self, student_id: str, name: str, age: int, email: str, course: str):
        self.student_id = self.validate_id(student_id)
        self.name = self.validate_name(name)
        self.age = self.validate_age(age)
        self.email = self.validate_email(email)
        self.course = self.validate_course(course)

    @staticmethod
    def validate_id(student_id: str) -> str:
        if not isinstance(student_id, str) or not student_id.strip():
            raise ValueError("Student ID must be a non-empty string.")
        return student_id.strip()

    @staticmethod
    def validate_name(name: str) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Name must be a non-empty string.")
        return name.strip()

    @staticmethod
    def validate_age(age: int) -> int:
        try:
            age_int = int(age)
        except (TypeError, ValueError):
            raise ValueError("Age must be a valid integer.")
        if not (5 <= age_int <= 120):
            raise ValueError("Age must be between 5 and 120.")
        return age_int

    @staticmethod
    def validate_email(email: str) -> str:
        if not isinstance(email, str) or not email.strip():
            raise ValueError("Email must be a non-empty string.")
        pattern = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
        if not re.match(pattern, email.strip()):
            raise ValueError("Invalid email format.")
        return email.strip()

    @staticmethod
    def validate_course(course: str) -> str:
        if not isinstance(course, str) or not course.strip():
            raise ValueError("Course must be a non-empty string.")
        return course.strip()

    def to_dict(self) -> dict:
        return {
            "student_id": self.student_id,
            "name": self.name,
            "age": self.age,
            "email": self.email,
            "course": self.course
        }
