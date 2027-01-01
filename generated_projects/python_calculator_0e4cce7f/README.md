# python_calculator_0e4cce7f

## Project Overview
`python_calculator_0e4cce7f` is a lightweight, reliable command-line calculator application written in Python. It provides a clean, object-oriented core computation module alongside an interactive menu-driven interface, allowing users to perform standard arithmetic operations with proper input validation and error handling.

## Key Features
* **Core Arithmetic Operations:** Supports addition, subtraction, multiplication, and division.
* **Interactive CLI Interface:** Menu-driven terminal application for easy navigation and computation.
* **Robust Input Validation:** Ensures that user entries are successfully parsed as valid numeric values before executing calculations.
* **Built-in Error Prevention:** Gracefully catches and reports invalid menu selections and runtime mathematical constraints.
* **Comprehensive Test Coverage:** Includes unit tests written with `pytest` covering normal operations and edge cases like division by zero.

## Technologies Used
* **Python 3.x** (Standard Library)
* **pytest** (Testing Framework)

## Project Structure
```text
python_calculator_0e4cce7f/
│
├── calculator.py          # Core Calculator class containing arithmetic logic
├── main.py                # Interactive CLI entry point and input helpers
├── requirements.txt       # Project dependencies documentation
└── tests/
    └── test_calculator.py # Unit tests for the Calculator class
```

## Installation Requirements
* Python 3.x installed on your system.
* `pytest` (optional, required only for running the unit test suite).

## Installation Steps
1. Clone or download the project repository to your local machine.
2. Navigate to the project root directory:
   ```bash
   cd python_calculator_0e4cce7f
   ```
3. *(Optional)* Install the testing dependencies if you plan to run tests:
   ```bash
   pip install pytest
   ```

## How to Run the Project
To launch the interactive calculator application, execute the `main.py` script from your terminal:
```bash
python main.py
```

To run the automated test suite using `pytest`:
```bash
pytest
```

## Usage Instructions
1. Run `python main.py`.
2. View the on-screen menu and select an operation by entering the corresponding number (1 through 5):
   * **1:** Add (+)
   * **2:** Subtract (-)
   * **3:** Multiply (*)
   * **4:** Divide (/)
   * **5:** Exit
3. When prompted, enter your first number and second number.
4. View the calculated result displayed directly in the terminal.
5. Repeat operations or select `5` to exit the program.

## Example Usage
```text
=== Python Calculator ===
Select operation:
1. Add (+)
2. Subtract (-)
3. Multiply (*)
4. Divide (/)
5. Exit

Enter choice (1-5): 1
Enter first number: 10
Enter second number: 5
Result: 10.0 + 5.0 = 15.0

Enter choice (1-5): 5
Exiting calculator. Goodbye!
```

## Error Handling
The application handles several potential runtime and user input errors:
* **Non-numeric Input:** If text or invalid characters are entered when numerical values are expected, the program catches the `ValueError`, displays an error message (`"Invalid input. Please enter a valid number."`), and prompts again.
* **Division by Zero:** Attempting to divide a number by `0` via the `Calculator.divide()` method explicitly raises a `ValueError` with the message `"Division by zero is not allowed."`, which is safely caught and printed to the user console without crashing the application.
* **Invalid Menu Choices:** Selecting an option outside the range of 1–5 results in a polite notification prompting a valid choice.

## Future Improvements
* Add support for advanced mathematical operations (e.g., exponentiation, square roots, logarithms).
* Implement history tracking to view past calculations during a session.
* Extend user interface options (e.g., a graphical user interface using Tkinter or a web-based interface).