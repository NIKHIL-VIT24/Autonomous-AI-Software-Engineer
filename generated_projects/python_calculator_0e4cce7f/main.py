from calculator import Calculator


def get_number(prompt: str) -> float:
    """Helper function to get a valid number from the user."""
    while True:
        try:
            return float(input(prompt))
        except ValueError:
            print("Invalid input. Please enter a valid number.")


def main():
    calc = Calculator()

    print("=== Python Calculator ===")
    print("Select operation:")
    print("1. Add (+)")
    print("2. Subtract (-)")
    print("3. Multiply (*)")
    print("4. Divide (/)")
    print("5. Exit")

    while True:
        choice = input("\nEnter choice (1-5): ").strip()

        if choice == '5':
            print("Exiting calculator. Goodbye!")
            break

        if choice in ('1', '2', '3', '4'):
            num1 = get_number("Enter first number: ")
            num2 = get_number("Enter second number: ")

            try:
                if choice == '1':
                    result = calc.add(num1, num2)
                    op = "+"
                elif choice == '2':
                    result = calc.subtract(num1, num2)
                    op = "-"
                elif choice == '3':
                    result = calc.multiply(num1, num2)
                    op = "*"
                elif choice == '4':
                    result = calc.divide(num1, num2)
                    op = "/"

                print(f"Result: {num1} {op} {num2} = {result}")
            except ValueError as e:
                print(f"Error: {e}")
        else:
            print("Invalid choice. Please select a valid option from the menu (1-5).")


if __name__ == "__main__":
    main()
