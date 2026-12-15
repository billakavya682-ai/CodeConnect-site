"""Built-in course content: assessments, practice questions and code examples.

The starter code of every assessment and practice question is its model answer,
so mentors can review the answers first. To hide an answer from students, edit
the assessment (Questions > Edit) or practice question and clear the starter code.
"""

WELCOME_CODE = '''name = "CodeConnect"
numbers = [4, 8, 15, 16, 23]
print("Welcome to", name)
print("Total:", sum(numbers))
print("Largest:", max(numbers))
'''

# ---------------------------------------------------------------- assessments
# cases: one per line, "input | expected output".
ASSESSMENTS = [
    {
        'title': 'Find the Largest Number',
        'description': 'Difficulty: Easy · Topic: Lists\n\nRead a line of space-separated integers and print the largest one.',
        'starter': '# Answer\nnumbers = list(map(int, input().split()))\nprint(max(numbers))\n',
        'sample_input': '10 25 7 42 18', 'expected': '42',
        'cases': '10 25 7 42 18 | 42\n5 12 8 3 | 12\n1 9 4 6 | 9\n-5 -2 -9 | -2\n7 | 7',
    },
    {
        'title': 'Sum of Digits',
        'description': 'Difficulty: Easy · Topic: Loops\n\nRead a non-negative integer and print the sum of its digits.\n\nExample: 1234 → 1 + 2 + 3 + 4 = 10',
        'starter': '# Answer\nn = input().strip()\ntotal = 0\nfor digit in n:\n    total += int(digit)\nprint(total)\n',
        'sample_input': '1234', 'expected': '10',
        'cases': '1234 | 10\n0 | 0\n9 | 9\n99999 | 45\n1001 | 2',
    },
    {
        'title': 'Palindrome Check',
        'description': 'Difficulty: Easy · Topic: Strings\n\nRead a word and print Yes if it reads the same forwards and backwards, otherwise print No. Ignore letter case.',
        'starter': '# Answer\nword = input().strip().lower()\nif word == word[::-1]:\n    print("Yes")\nelse:\n    print("No")\n',
        'sample_input': 'racecar', 'expected': 'Yes',
        'cases': 'racecar | Yes\nhello | No\nLevel | Yes\na | Yes\nab | No',
    },
    {
        'title': 'Count the Vowels',
        'description': 'Difficulty: Easy · Topic: Strings\n\nRead a sentence and print how many vowels (a, e, i, o, u) it contains. Count both upper and lower case.',
        'starter': '# Answer\ntext = input().lower()\ncount = 0\nfor ch in text:\n    if ch in "aeiou":\n        count += 1\nprint(count)\n',
        'sample_input': 'Programming is fun', 'expected': '5',
        'cases': 'Programming is fun | 5\nAEIOU | 5\nrhythm | 0\nHello World | 3\nPython | 1',
    },
    {
        'title': 'FizzBuzz Number',
        'description': 'Difficulty: Easy · Topic: Conditions\n\nRead an integer n. Print FizzBuzz if it is divisible by 3 and 5, Fizz if divisible by 3 only, Buzz if divisible by 5 only, otherwise print the number itself.',
        'starter': '# Answer\nn = int(input())\nif n % 15 == 0:\n    print("FizzBuzz")\nelif n % 3 == 0:\n    print("Fizz")\nelif n % 5 == 0:\n    print("Buzz")\nelse:\n    print(n)\n',
        'sample_input': '15', 'expected': 'FizzBuzz',
        'cases': '15 | FizzBuzz\n9 | Fizz\n10 | Buzz\n7 | 7\n30 | FizzBuzz',
    },
    {
        'title': 'Prime Number Check',
        'description': 'Difficulty: Medium · Topic: Loops / Math\n\nRead an integer n and print Prime if it is a prime number, otherwise print Not Prime.',
        'starter': '# Answer\nn = int(input())\nis_prime = n > 1\nfor d in range(2, int(n ** 0.5) + 1):\n    if n % d == 0:\n        is_prime = False\n        break\nprint("Prime" if is_prime else "Not Prime")\n',
        'sample_input': '17', 'expected': 'Prime',
        'cases': '17 | Prime\n1 | Not Prime\n2 | Prime\n21 | Not Prime\n97 | Prime\n100 | Not Prime',
    },
]

# ---------------------------------------------------------------- practice questions
PRACTICE_QUESTIONS = [
    {
        'title': 'Greet the User',
        'description': 'Read a name and print a greeting in the form: Hello, <name>!',
        'starter': '# Answer\nname = input()\nprint(f"Hello, {name}!")\n',
        'sample_input': 'Asha', 'expected': 'Hello, Asha!',
    },
    {
        'title': 'Even or Odd',
        'description': 'Read an integer and print Even or Odd.',
        'starter': '# Answer\nn = int(input())\nif n % 2 == 0:\n    print("Even")\nelse:\n    print("Odd")\n',
        'sample_input': '7', 'expected': 'Odd',
    },
    {
        'title': 'Grade Calculator',
        'description': 'Read a mark from 0 to 100 and print the grade:\n90 and above → A, 75–89 → B, 60–74 → C, 40–59 → D, below 40 → F',
        'starter': '# Answer\nmark = int(input())\nif mark >= 90:\n    print("A")\nelif mark >= 75:\n    print("B")\nelif mark >= 60:\n    print("C")\nelif mark >= 40:\n    print("D")\nelse:\n    print("F")\n',
        'sample_input': '85', 'expected': 'B',
    },
    {
        'title': 'Multiplication Table',
        'description': 'Read a number n and print its multiplication table from 1 to 10, one line each, in the form: n x i = result',
        'starter': '# Answer\nn = int(input())\nfor i in range(1, 11):\n    print(f"{n} x {i} = {n * i}")\n',
        'sample_input': '3',
        'expected': '\n'.join(f'3 x {i} = {3 * i}' for i in range(1, 11)),
    },
    {
        'title': 'Fibonacci Series',
        'description': 'Read n and print the first n Fibonacci numbers separated by spaces, starting from 0.',
        'starter': '# Answer\nn = int(input())\na, b = 0, 1\nseries = []\nfor _ in range(n):\n    series.append(a)\n    a, b = b, a + b\nprint(*series)\n',
        'sample_input': '7', 'expected': '0 1 1 2 3 5 8',
    },
    {
        'title': 'Leap Year',
        'description': 'Read a year and print Leap year or Not a leap year.\nA year is a leap year if it is divisible by 4, except century years, which must be divisible by 400.',
        'starter': '# Answer\nyear = int(input())\nif (year % 4 == 0 and year % 100 != 0) or year % 400 == 0:\n    print("Leap year")\nelse:\n    print("Not a leap year")\n',
        'sample_input': '2024', 'expected': 'Leap year',
    },
]

# ---------------------------------------------------------------- code examples
# Short (5-line) runnable snippets students can load into the practice room.
CODE_EXAMPLES = [
    ('Variables and printing', '''name = "Asha"
age = 20
print("Name:", name)
print(f"{name} is {age} years old")
print("Next year:", age + 1)
''', ''),
    ('If / else', '''marks = 72
if marks >= 40:
    print("Pass")
else:
    print("Fail")
''', ''),
    ('For loop', '''total = 0
for i in range(1, 6):
    print(i, "squared is", i * i)
    total += i
print("Sum:", total)
''', ''),
    ('Lists', '''fruits = ["apple", "banana", "cherry"]
fruits.append("mango")
print(fruits)
print("First:", fruits[0], "Last:", fruits[-1])
print("Count:", len(fruits))
''', ''),
    ('Dictionaries', '''student = {"name": "Kavya", "score": 88}
student["city"] = "Hyderabad"
for key, value in student.items():
    print(key, "->", value)
print("Keys:", list(student))
''', ''),
    ('Functions', '''def square(n):
    return n * n

for value in [2, 5, 9]:
    print(value, "->", square(value))
''', ''),
]
