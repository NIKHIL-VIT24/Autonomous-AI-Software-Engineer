from student import StudentManager

def print_menu():
    print("--- Student Management System ---")
    print("1. Add Student")
    print("2. View Students")
    print("3. Search Student")
    print("4. Delete Student")
    print("5. Exit")

def main():
    manager = StudentManager()

    while True:
        print_menu()
        try:
            choice = input("Enter your choice (1-5): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting Student Management System. Goodbye!")
            break

        if choice == '1':
            try:
                student_id = input("Enter Student ID: ").strip()
                name = input("Enter Name: ").strip()
                age_input = input("Enter Age: ").strip()
                try:
                    age = int(age_input)
                except ValueError:
                    print("Error: Age must be a valid integer.")
                    continue
                grade = input("Enter Grade: ").strip()
                email = input("Enter Email: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nOperation cancelled.")
                break

            try:
                manager.add_student(student_id, name, age, grade, email)
                print(f"Successfully added student {name}.")
            except ValueError as e:
                print(f"Error: {e}")

        elif choice == '2':
            students = manager.view_students()
            if not students:
                print("No student records found.")
            else:
                print(f"\n{'ID':<10} | {'Name':<20} | {'Age':<5} | {'Grade':<8} | {'Email'}")
                print("-" * 70)
                for s in students:
                    print(f"{s.student_id:<10} | {s.name:<20} | {s.age:<5} | {s.grade:<8} | {s.email}")

        elif choice == '3':
            try:
                query = input("Enter Student ID or Name to search: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nOperation cancelled.")
                break
            results = manager.search_student(query)
            if not results:
                print("No matching students found.")
            else:
                print(f"\n{'ID':<10} | {'Name':<20} | {'Age':<5} | {'Grade':<8} | {'Email'}")
                print("-" * 70)
                for s in results:
                    print(f"{s.student_id:<10} | {s.name:<20} | {s.age:<5} | {s.grade:<8} | {s.email}")

        elif choice == '4':
            try:
                student_id = input("Enter Student ID to delete: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nOperation cancelled.")
                break
            success = manager.delete_student(student_id)
            if success:
                print(f"Student with ID {student_id} successfully deleted.")
            else:
                print(f"Student with ID {student_id} not found.")

        elif choice == '5':
            print("Exiting Student Management System. Goodbye!")
            break
        else:
            print("Invalid choice. Please enter a number between 1 and 5.")

if __name__ == "__main__":
    main()
