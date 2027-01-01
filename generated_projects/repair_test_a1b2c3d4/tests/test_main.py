import sys
from io import StringIO
import main

def test_greet(capsys):
    # Call the greet function which prints to stdout
    main.greet()
    captured = capsys.readouterr()
    assert captured.out == "Hello from DevPilot AI!\n"
