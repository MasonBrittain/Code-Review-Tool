# 🔍 Python Code Reviewer

An AI-powered code analysis tool that detects bugs, security vulnerabilities, readability issues, and performance problems in Python code.

## Tech Stack
- **Static Analysis:** Pylint, Bandit
  
- **AI Analysis:** Claude Sonnet 4.5 (Anthropic API)

- **Language:** Python 3.7+

- **Libraries:** anthropic, python-dotenv

## Key Files
**code_reviewer.py** – Main analyzer with static & AI layers

**.env** – API key storage (gitignored)

**requirements.txt** – Dependencies


##  Features
Bug Detection – Logic errors, edge cases, runtime failures

Security Scanning – Vulnerabilities, unsafe patterns

Readability Analysis – Code clarity, maintainability
 
Performance Checks – Inefficient patterns, optimizations
 
AI-Powered Deep Analysis – Finds subtle issues static tools miss
 
Detailed Reports – Categorized by severity with suggestions
 
## Setup
 
```bash
git clone https://github.com/MasonBrittain/python-code-reviewer.git
cd python-code-reviewer
pip install -r requirements.txt
```

## Usage
**Static Analysis Only:**
```
from code_reviewer import CodeReviewer

reviewer = CodeReviewer(use_ai=False)

results = reviewer.review(code)

reviewer.print_report(results)
```

**With AI Analysis:**
```
from dotenv import load_dotenv
load_dotenv()

reviewer = CodeReviewer(use_ai=True)

results = reviewer.review(code)

reviewer.print_report(results)
```
## Cost
Claude Sonnet 4.5 pricing:

100-line file: ~$0.01-$0.05

1000-line file: ~$0.10-$0.50


