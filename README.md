Python Code Reviewer 🔍
AI-powered Python code analysis tool that detects bugs, security issues, readability problems, and performance bottlenecks.
Features
 
Static Analysis: Pylint + Bandit for proven bug and security detection
AI Analysis: Claude AI finds subtle logic errors and design issues
Comprehensive Reports: Categorized by severity with actionable suggestions

Installation
bashpip install pylint bandit anthropic python-dotenv
Quick Start
Basic Usage (Static Analysis Only)
pythonfrom code_reviewer import CodeReviewer

code = """
def divide(a, b):
    return a / b
"""

reviewer = CodeReviewer(use_ai=False)
results = reviewer.review(code)
reviewer.print_report(results)
With AI Analysis
1. Get API key from Anthropic Console
2. Set environment variable:
bash# Windows
set ANTHROPIC_API_KEY=sk-ant-your-key-here

# Mac/Linux
export ANTHROPIC_API_KEY='sk-ant-your-key-here'
3. Run with AI:
pythonreviewer = CodeReviewer(use_ai=True)
results = reviewer.review(code)
reviewer.print_report(results)
Using .env File (Recommended)
Create .env file:
ANTHROPIC_API_KEY=sk-ant-your-key-here
Add to code:
pythonfrom dotenv import load_dotenv
load_dotenv()
⚠️ Add .env to your .gitignore!
Cost
AI analysis with Claude Sonnet 4.5:

100-line file: ~$0.01-$0.05
1000-line file: ~$0.10-$0.50

License
MIT License
