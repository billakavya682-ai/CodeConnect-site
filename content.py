"""Built-in course content: assessments, practice questions and code examples.

Each assessment and practice question carries a reference ``solution`` that is
used only by the test suite to prove the test cases are correct. Solutions are
never stored in the database or shown to students.
"""

WELCOME_CODE = '''# Welcome to your practice room.
# Code here is saved automatically and shared live with your mentor.
# Press Run (Ctrl + Enter) to execute it.

name = "CodeConnect"
for i in range(1, 4):
    print(f"{i}. Hello from {name}!")
'''

# ---------------------------------------------------------------- assessments
# cases: one per line, "input | expected output". Input and output are single lines.
ASSESSMENTS = [
    {
        'title': 'Find the Largest Number',
        'description': 'Difficulty: Easy · Topic: Lists\n\nRead a line of space-separated integers and print the largest one.',
        'starter': 'numbers = list(map(int, input().split()))\n# Print the largest number\n',
        'sample_input': '10 25 7 42 18', 'expected': '42',
        'cases': '10 25 7 42 18 | 42\n5 12 8 3 | 12\n1 9 4 6 | 9\n-5 -2 -9 | -2\n7 | 7',
        'solution': 'print(max(map(int, input().split())))',
    },
    {
        'title': 'Sum of Digits',
        'description': 'Difficulty: Easy · Topic: Loops\n\nRead a non-negative integer and print the sum of its digits.\n\nExample: 1234 → 1 + 2 + 3 + 4 = 10',
        'starter': 'n = input().strip()\n# Add up every digit of n\n',
        'sample_input': '1234', 'expected': '10',
        'cases': '1234 | 10\n0 | 0\n9 | 9\n99999 | 45\n1001 | 2',
        'solution': 'print(sum(int(d) for d in input().strip()))',
    },
    {
        'title': 'Palindrome Check',
        'description': 'Difficulty: Easy · Topic: Strings\n\nRead a word and print Yes if it reads the same forwards and backwards, otherwise print No. Ignore letter case.',
        'starter': 'word = input().strip()\n# Print Yes or No\n',
        'sample_input': 'racecar', 'expected': 'Yes',
        'cases': 'racecar | Yes\nhello | No\nLevel | Yes\na | Yes\nab | No',
        'solution': 'w = input().strip().lower()\nprint("Yes" if w == w[::-1] else "No")',
    },
    {
        'title': 'Count the Vowels',
        'description': 'Difficulty: Easy · Topic: Strings\n\nRead a sentence and print how many vowels (a, e, i, o, u) it contains. Count both upper and lower case.',
        'starter': 'text = input()\n# Count the vowels in text\n',
        'sample_input': 'Programming is fun', 'expected': '5',
        'cases': 'Programming is fun | 5\nAEIOU | 5\nrhythm | 0\nHello World | 3\nPython | 1',
        'solution': 'print(sum(ch in "aeiou" for ch in input().lower()))',
    },
    {
        'title': 'FizzBuzz Number',
        'description': 'Difficulty: Easy · Topic: Conditions\n\nRead an integer n. Print FizzBuzz if it is divisible by 3 and 5, Fizz if divisible by 3 only, Buzz if divisible by 5 only, otherwise print the number itself.',
        'starter': 'n = int(input())\n# Use if / elif / else\n',
        'sample_input': '15', 'expected': 'FizzBuzz',
        'cases': '15 | FizzBuzz\n9 | Fizz\n10 | Buzz\n7 | 7\n30 | FizzBuzz',
        'solution': 'n = int(input())\nprint("FizzBuzz" if n % 15 == 0 else "Fizz" if n % 3 == 0 else "Buzz" if n % 5 == 0 else n)',
    },
    {
        'title': 'Factorial',
        'description': 'Difficulty: Easy · Topic: Loops / Recursion\n\nRead a non-negative integer n and print n! (n factorial). Remember that 0! = 1.',
        'starter': 'n = int(input())\n# Compute n factorial without using math.factorial\n',
        'sample_input': '5', 'expected': '120',
        'cases': '5 | 120\n0 | 1\n1 | 1\n10 | 3628800\n3 | 6',
        'solution': 'r = 1\nfor i in range(2, int(input()) + 1):\n    r *= i\nprint(r)',
    },
    {
        'title': 'Prime Number Check',
        'description': 'Difficulty: Medium · Topic: Loops / Math\n\nRead an integer n and print Prime if it is a prime number, otherwise print Not Prime.',
        'starter': 'n = int(input())\n# A prime has exactly two divisors: 1 and itself\n',
        'sample_input': '17', 'expected': 'Prime',
        'cases': '17 | Prime\n1 | Not Prime\n2 | Prime\n21 | Not Prime\n97 | Prime\n100 | Not Prime',
        'solution': 'n = int(input())\nprint("Prime" if n > 1 and all(n % d for d in range(2, int(n ** 0.5) + 1)) else "Not Prime")',
    },
    {
        'title': 'Second Largest Number',
        'description': 'Difficulty: Medium · Topic: Lists\n\nRead space-separated integers and print the second largest distinct value. If there is no second distinct value, print None.',
        'starter': 'numbers = list(map(int, input().split()))\n# Watch out for duplicates\n',
        'sample_input': '4 1 9 7 9', 'expected': '7',
        'cases': '4 1 9 7 9 | 7\n5 5 5 | None\n1 2 | 1\n10 20 30 40 | 30\n-1 -3 -2 | -2',
        'solution': 'u = sorted(set(map(int, input().split())))\nprint(u[-2] if len(u) > 1 else None)',
    },
    {
        'title': 'Reverse the Words',
        'description': 'Difficulty: Medium · Topic: Strings / Lists\n\nRead a sentence and print its words in reverse order, separated by single spaces.',
        'starter': 'sentence = input()\n# Hint: split(), reverse, join()\n',
        'sample_input': 'hello world from python', 'expected': 'python from world hello',
        'cases': 'hello world from python | python from world hello\none | one\nI love coding | coding love I\n  extra   spaces here  | here spaces extra',
        'solution': 'print(" ".join(input().split()[::-1]))',
    },
    {
        'title': 'Anagram Check',
        'description': 'Difficulty: Medium · Topic: Strings / Sorting\n\nRead two words separated by a space. Print Yes if they are anagrams of each other (same letters, any order, ignore case), otherwise print No.',
        'starter': 'first, second = input().split()\n# Compare the letters of both words\n',
        'sample_input': 'listen silent', 'expected': 'Yes',
        'cases': 'listen silent | Yes\napple paper | No\nDusty Study | Yes\nab abc | No\nevil vile | Yes',
        'solution': 'a, b = input().lower().split()\nprint("Yes" if sorted(a) == sorted(b) else "No")',
    },
    {
        'title': 'Most Frequent Word',
        'description': 'Difficulty: Medium · Topic: Dictionaries\n\nRead a sentence of lowercase words and print the word that appears most often. If several words tie, print the one that appears first in the sentence.',
        'starter': 'words = input().split()\n# Count with a dictionary\n',
        'sample_input': 'the cat and the hat', 'expected': 'the',
        'cases': 'the cat and the hat | the\na b b a c | a\nhello | hello\nx y z z y z | z\nred blue green blue | blue',
        'solution': 'w = input().split()\nprint(max(w, key=lambda x: (w.count(x), -w.index(x))))',
    },
    {
        'title': 'Temperature Converter',
        'description': 'Difficulty: Easy · Topic: Arithmetic / Formatting\n\nRead a temperature in Celsius and print it in Fahrenheit with exactly one decimal place.\n\nFormula: F = C × 9 / 5 + 32',
        'starter': 'celsius = float(input())\n# Print with one decimal place, e.g. f"{value:.1f}"\n',
        'sample_input': '100', 'expected': '212.0',
        'cases': '100 | 212.0\n0 | 32.0\n37 | 98.6\n-40 | -40.0\n25.5 | 77.9',
        'solution': 'print(f"{float(input()) * 9 / 5 + 32:.1f}")',
    },
]

# ---------------------------------------------------------------- practice questions
PRACTICE_QUESTIONS = [
    {
        'title': 'Greet the User',
        'description': 'Read a name and print a greeting in the form: Hello, <name>!',
        'starter': 'name = input()\n',
        'sample_input': 'Asha', 'expected': 'Hello, Asha!',
        'solution': 'print(f"Hello, {input()}!")',
    },
    {
        'title': 'Even or Odd',
        'description': 'Read an integer and print Even or Odd.',
        'starter': 'n = int(input())\n',
        'sample_input': '7', 'expected': 'Odd',
        'solution': 'print("Even" if int(input()) % 2 == 0 else "Odd")',
    },
    {
        'title': 'Grade Calculator',
        'description': 'Read a mark from 0 to 100 and print the grade:\n90 and above → A, 75–89 → B, 60–74 → C, 40–59 → D, below 40 → F',
        'starter': 'mark = int(input())\n# Use if / elif / else\n',
        'sample_input': '85', 'expected': 'B',
        'solution': 'm = int(input())\nprint("A" if m >= 90 else "B" if m >= 75 else "C" if m >= 60 else "D" if m >= 40 else "F")',
    },
    {
        'title': 'Multiplication Table',
        'description': 'Read a number n and print its multiplication table from 1 to 10, one line each, in the form: n x i = result',
        'starter': 'n = int(input())\nfor i in range(1, 11):\n    pass  # print one line of the table\n',
        'sample_input': '3',
        'expected': '\n'.join(f'3 x {i} = {3 * i}' for i in range(1, 11)),
        'solution': 'n = int(input())\nfor i in range(1, 11):\n    print(f"{n} x {i} = {n * i}")',
    },
    {
        'title': 'Star Triangle',
        'description': 'Read a number n and print a right-angled triangle of stars with n rows.',
        'starter': 'n = int(input())\n',
        'sample_input': '4', 'expected': '*\n**\n***\n****',
        'solution': 'for i in range(1, int(input()) + 1):\n    print("*" * i)',
    },
    {
        'title': 'Sum and Average',
        'description': 'Read space-separated numbers. Print their sum on the first line and their average rounded to 2 decimal places on the second line.',
        'starter': 'numbers = list(map(float, input().split()))\n',
        'sample_input': '3 5 8', 'expected': '16.0\n5.33',
        'solution': 'n = list(map(float, input().split()))\nprint(sum(n))\nprint(round(sum(n) / len(n), 2))',
    },
    {
        'title': 'Fibonacci Series',
        'description': 'Read n and print the first n Fibonacci numbers separated by spaces, starting from 0.',
        'starter': 'n = int(input())\na, b = 0, 1\n',
        'sample_input': '7', 'expected': '0 1 1 2 3 5 8',
        'solution': 'n = int(input())\na, b, out = 0, 1, []\nfor _ in range(n):\n    out.append(a)\n    a, b = b, a + b\nprint(*out)',
    },
    {
        'title': 'Leap Year',
        'description': 'Read a year and print Leap year or Not a leap year.\nA year is a leap year if it is divisible by 4, except century years, which must be divisible by 400.',
        'starter': 'year = int(input())\n',
        'sample_input': '2024', 'expected': 'Leap year',
        'solution': 'y = int(input())\nprint("Leap year" if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else "Not a leap year")',
    },
    {
        'title': 'Remove Duplicates',
        'description': 'Read space-separated values and print them without duplicates, keeping the order of first appearance.',
        'starter': 'items = input().split()\n',
        'sample_input': '3 1 3 2 1', 'expected': '3 1 2',
        'solution': 'print(*dict.fromkeys(input().split()))',
    },
    {
        'title': 'Character Count',
        'description': 'Read a word and print each distinct character with its count, one per line, in alphabetical order, in the form: char count',
        'starter': 'word = input()\ncounts = {}\n',
        'sample_input': 'banana', 'expected': 'a 3\nb 1\nn 2',
        'solution': 'w = input()\nfor ch in sorted(set(w)):\n    print(ch, w.count(ch))',
    },
    {
        'title': 'Circle Area Function',
        'description': 'Write a function area(radius) that returns the area of a circle (use math.pi). Read a radius and print the area rounded to 2 decimal places.',
        'starter': 'import math\n\ndef area(radius):\n    return 0  # replace with the area formula\n\nr = float(input())\nprint(round(area(r), 2))\n',
        'sample_input': '2', 'expected': '12.57',
        'solution': 'import math\ndef area(r):\n    return math.pi * r * r\nprint(round(area(float(input())), 2))',
    },
    {
        'title': 'Title Case Converter',
        'description': 'Read a sentence and print it with the first letter of every word in upper case and the rest in lower case.',
        'starter': 'sentence = input()\n',
        'sample_input': 'hello wORLD from codeconnect', 'expected': 'Hello World From Codeconnect',
        'solution': 'print(" ".join(w.capitalize() for w in input().split()))',
    },
]

# ---------------------------------------------------------------- code examples
# Short, runnable snippets students can load into the practice room.
CODE_EXAMPLES = [
    ('Variables and printing', '''name = "Asha"
age = 20
height = 1.62

print("Name:", name)
print(f"{name} is {age} years old and {height} m tall.")
print(type(name), type(age), type(height))
''', ''),
    ('Reading input', '''# Type values in "Standard input" below, one per line.
name = input()
age = int(input())
print(f"Hi {name}, next year you will be {age + 1}.")
''', 'Ravi\n21'),
    ('If / elif / else', '''marks = 72

if marks >= 90:
    grade = "A"
elif marks >= 75:
    grade = "B"
elif marks >= 60:
    grade = "C"
else:
    grade = "F"
print("Grade:", grade)
''', ''),
    ('For loop and range', '''for i in range(1, 6):
    print(i, "squared is", i * i)

total = 0
for n in range(1, 101):
    total += n
print("Sum of 1 to 100 =", total)
''', ''),
    ('While loop', '''n = 10
steps = 0
while n != 1:
    n = n // 2 if n % 2 == 0 else 3 * n + 1
    steps += 1
print("Reached 1 in", steps, "steps")
''', ''),
    ('Lists', '''fruits = ["apple", "banana", "cherry"]
fruits.append("mango")
fruits.insert(0, "kiwi")

print(fruits)
print("First:", fruits[0], "| Last:", fruits[-1])
print("Sorted:", sorted(fruits))
print("Count:", len(fruits))
''', ''),
    ('List comprehension', '''numbers = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]

squares = [n * n for n in numbers]
evens = [n for n in numbers if n % 2 == 0]

print("Squares:", squares)
print("Evens:", evens)
''', ''),
    ('Dictionaries', '''student = {"name": "Kavya", "course": "Python", "score": 88}
student["city"] = "Hyderabad"

for key, value in student.items():
    print(f"{key:>7}: {value}")

print("Has score?", "score" in student)
''', ''),
    ('String methods', '''text = "  Real-Time Collaborative Coding  "

print(text.strip())
print(text.lower().strip())
print(text.split())
print("Words:", len(text.split()))
print("Reversed:", text.strip()[::-1])
''', ''),
    ('Functions', '''def is_even(n):
    return n % 2 == 0

def describe(n):
    kind = "even" if is_even(n) else "odd"
    return f"{n} is {kind}"

for value in [3, 8, 15]:
    print(describe(value))
''', ''),
    ('Error handling', '''values = ["10", "abc", "0"]

for v in values:
    try:
        result = 100 / int(v)
        print(f"100 / {v} = {result}")
    except ValueError:
        print(f"'{v}' is not a number")
    except ZeroDivisionError:
        print("Cannot divide by zero")
''', ''),
    ('Classes', '''class BankAccount:
    def __init__(self, owner, balance=0):
        self.owner = owner
        self.balance = balance

    def deposit(self, amount):
        self.balance += amount
        return self.balance

account = BankAccount("Vinay", 500)
account.deposit(250)
print(f"{account.owner} has {account.balance}")
''', ''),
]
