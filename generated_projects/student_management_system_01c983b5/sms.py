from models import Student

class StudentManagementSystem:
    def __init__(self):
        self.students = {}

    def add_student(self, student_id: str, name: str, age: int, email: str, course: str) -> Student:
        cleaned_id = Student.validate_id(student_id)
        if cleaned_id in self.students:
            raise ValueError(f"Student with ID '{cleaned_id}' already exists.")
        
        student = Student(cleaned_id, name, age, email, course)
        self.students[cleaned_id] = student
        return student

    def view_student(self, student_id: str) -> Student:
        cleaned_id = student_id.strip() if isinstance(student_id, str) else student_id
        student = self.students.get(cleaned_id)
        if student is None:
            cleaned_id = Student.validate_id(student_id)
            student = self.students.get(cleaned_id)
            if student is None:
                raise KeyError(f"Student with ID '{cleaned_id}' not found.")
        return student

    def view_all_students(self) -> list:
        return list(self.students.values())

    def update_student(self, student_id: str, name: str = None, age: int = None, email: str = None, course: str = None) -> Student:
        student = self.view_student(student_id)
        
        if name is not None:
            student.name = Student.validate_name(name)
        if age is not None:
            student.age = Student.validate_age(age)
        if email is not None:
            student.email = Student.validate_email(email)
        if course is not None:
            student.course = Student.validate_course(course)
            
        return student

    def delete_student(self, student_id: str) -> bool:
        cleaned_id = student_id.strip() if isinstance(student_id, str) else student_id
        if cleaned_id not in self.students:
            cleaned_id = Student.validate_id(student_id)
            if cleaned_id not in self.students:
                raise KeyError(f"Student with ID '{cleaned_id}' not found.")
        del self.students[cleaned_id]
        return True
