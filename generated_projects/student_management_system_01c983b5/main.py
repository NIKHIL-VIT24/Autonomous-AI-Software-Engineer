from sms import StudentManagementSystem

def print_menu():
    print("\n--- Student Management System ---")
    print("1. Add Student")
    print("2. View Student")
    print("3. View All Students")
    print("4. Update Student")
    print("5. Delete Student")
    print("6. Exit")

def main():
    sms = StudentManagementSystem()
    
    while True:
        print_menu()
        try:
            raw_choice = input("Enter your choice (1-6): ")
        except (EOFError, KeyboardInterrupt):
            print("\nExiting Student Management System. Goodbye!")
            break
            
        choice = raw_choice.strip()
        
        try:
            if choice == '1':
                sid = input("Enter Student ID: ")
                name = input("Enter Name: ")
                age = input("Enter Age: ")
                email = input("Enter Email: ")
                course = input("Enter Course: ")
                
                student = sms.add_student(sid, name, age, email, course)
                print(f"Success: Added student {student.name} ({student.student_id}).")
                
            elif choice == '2':
                sid = input("Enter Student ID to view: ")
                s = sms.view_student(sid)
                print(f"\nDetails for {s.student_id}:")
                print(f"Name: {s.name}\nAge: {s.age}\nEmail: {s.email}\nCourse: {s.course}")
                
            elif choice == '3':
                students = sms.view_all_students()
                if not students:
                    print("No students registered.")
                else:
                    print("\nAll Students:")
                    for s in students:
                        print(f"ID: {s.student_id} | Name: {s.name} | Age: {s.age} | Email: {s.email} | Course: {s.course}")
                        
            elif choice == '4':
                sid = input("Enter Student ID to update: ")
                # Check if exists first
                sms.view_student(sid)
                print("Leave blank to keep current value.")
                name = input("New Name: ").strip() or None
                age_input = input("New Age: ").strip()
                age = int(age_input) if age_input else None
                email = input("New Email: ").strip() or None
                course = input("New Course: ").strip() or None
                
                updated = sms.update_student(sid, name=name, age=age, email=email, course=course)
                print(f"Success: Updated student {updated.student_id}.")
                
            elif choice == '5':
                sid = input("Enter Student ID to delete: ")
                sms.delete_student(sid)
                print(f"Success: Deleted student {sid}.")
                
            elif choice == '6':
                print("Exiting Student Management System. Goodbye!")
                break
            else:
                print("Invalid choice. Please enter a number between 1 and 6.")
        except (ValueError, KeyError) as e:
            print(f"Error: {e}")
        except (EOFError, KeyboardInterrupt):
            print("\nExiting Student Management System. Goodbye!")
            break
        except Exception as e:
            print(f"An unexpected error occurred: {e}")

if __name__ == '__main__':
    main()
