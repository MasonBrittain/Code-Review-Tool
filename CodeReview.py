"""
Python Code Reviewer Framework
A modular code analysis tool combining static analysis with AI-powered reviews
"""

import subprocess
import json
from typing import Dict, List, Any
from dataclasses import dataclass, asdict
from enum import Enum
import tempfile
import os
import anthropic
import re


class Severity(Enum):
    """Issue severity levels"""
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class IssueCategory(Enum):
    """Categories of code issues"""
    BUG = "bug"
    SECURITY = "security"
    READABILITY = "readability"
    PERFORMANCE = "performance"
    STYLE = "style"


@dataclass
class CodeIssue:
    """Represents a single code issue found during analysis"""
    category: IssueCategory
    severity: Severity
    message: str
    line: int = None
    column: int = None
    code: str = None
    tool: str = None
    suggestion: str = None

    def to_dict(self) -> Dict:
        return asdict(self)


class StaticAnalyzer:
    """Base class for static analysis tools"""
    
    def __init__(self):
        self.name = self.__class__.__name__
    
    def analyze(self, code: str, file_path: str = None) -> List[CodeIssue]:
        """Analyze code and return list of issues"""
        raise NotImplementedError


class PylintAnalyzer(StaticAnalyzer):
    """Pylint-based static analysis"""
    
    def analyze(self, code: str, file_path: str = None) -> List[CodeIssue]:
        issues = []
        
        # Create temporary file if no path provided
        if file_path is None:
            with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
                f.write(code)
                file_path = f.name
            temp_file = True
        else:
            temp_file = False
        
        try:
            # Run pylint with JSON output
            result = subprocess.run(
                ['pylint', file_path, '--output-format=json'],
                capture_output=True,
                text=True
            )
            
            # Parse JSON output
            if result.stdout:
                pylint_issues = json.loads(result.stdout)
                
                for issue in pylint_issues:
                    # Map pylint types to our categories
                    category = self._map_category(issue.get('type', ''))
                    severity = self._map_severity(issue.get('type', ''))
                    
                    issues.append(CodeIssue(
                        category=category,
                        severity=severity,
                        message=issue.get('message', ''),
                        line=issue.get('line'),
                        column=issue.get('column'),
                        code=issue.get('symbol', ''),
                        tool='pylint'
                    ))
        
        except FileNotFoundError:
            print("Warning: pylint not installed. Run: pip install pylint")
        except json.JSONDecodeError:
            print("Warning: Could not parse pylint output")
        finally:
            # Clean up temp file
            if temp_file and os.path.exists(file_path):
                os.unlink(file_path)
        
        return issues
    
    def _map_category(self, pylint_type: str) -> IssueCategory:
        """Map pylint issue types to our categories"""
        mapping = {
            'error': IssueCategory.BUG,
            'warning': IssueCategory.BUG,
            'convention': IssueCategory.STYLE,
            'refactor': IssueCategory.READABILITY,
        }
        return mapping.get(pylint_type, IssueCategory.STYLE)
    
    def _map_severity(self, pylint_type: str) -> Severity:
        """Map pylint issue types to severity levels"""
        mapping = {
            'error': Severity.HIGH,
            'warning': Severity.MEDIUM,
            'convention': Severity.LOW,
            'refactor': Severity.LOW,
        }
        return mapping.get(pylint_type, Severity.INFO)


class BanditAnalyzer(StaticAnalyzer):
    """Bandit security analyzer"""
    
    def analyze(self, code: str, file_path: str = None) -> List[CodeIssue]:
        issues = []
        
        # Create temporary file if no path provided
        if file_path is None:
            with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False) as f:
                f.write(code)
                file_path = f.name
            temp_file = True
        else:
            temp_file = False
        
        try:
            # Run bandit with JSON output
            result = subprocess.run(
                ['bandit', '-f', 'json', file_path],
                capture_output=True,
                text=True
            )
            
            # Parse JSON output
            if result.stdout:
                bandit_results = json.loads(result.stdout)
                
                for issue in bandit_results.get('results', []):
                    issues.append(CodeIssue(
                        category=IssueCategory.SECURITY,
                        severity=self._map_severity(issue.get('issue_severity', '')),
                        message=issue.get('issue_text', ''),
                        line=issue.get('line_number'),
                        code=issue.get('test_id', ''),
                        tool='bandit',
                        suggestion=issue.get('more_info', '')
                    ))
        
        except FileNotFoundError:
            print("Warning: bandit not installed. Run: pip install bandit")
        except json.JSONDecodeError:
            print("Warning: Could not parse bandit output")
        finally:
            # Clean up temp file
            if temp_file and os.path.exists(file_path):
                os.unlink(file_path)
        
        return issues
    
    def _map_severity(self, bandit_severity: str) -> Severity:
        """Map bandit severity to our levels"""
        mapping = {
            'HIGH': Severity.CRITICAL,
            'MEDIUM': Severity.MEDIUM,
            'LOW': Severity.LOW,
        }
        return mapping.get(bandit_severity.upper(), Severity.INFO)


class PerformanceAnalyzer(StaticAnalyzer):
    """Simple pattern-based performance analyzer"""
    
    def analyze(self, code: str, file_path: str = None) -> List[CodeIssue]:
        issues = []
        lines = code.split('\n')
        
        for line_num, line in enumerate(lines, 1):
            # Check for common performance anti-patterns
            
            # Inefficient string concatenation in loops
            if 'for ' in line and '+=' in line and any(q in line for q in ['"', "'"]):
                issues.append(CodeIssue(
                    category=IssueCategory.PERFORMANCE,
                    severity=Severity.MEDIUM,
                    message="String concatenation in loop detected. Consider using join() or list comprehension",
                    line=line_num,
                    tool='performance_analyzer',
                    suggestion="Use ''.join() for efficient string building"
                ))
            
            # Multiple list iterations
            if line.count('for ') > 1 and 'in ' in line:
                issues.append(CodeIssue(
                    category=IssueCategory.PERFORMANCE,
                    severity=Severity.LOW,
                    message="Multiple iterations detected. Consider combining if possible",
                    line=line_num,
                    tool='performance_analyzer'
                ))
            
            # Unnecessary list comprehension to set/dict
            if 'set([' in line or 'dict([' in line:
                issues.append(CodeIssue(
                    category=IssueCategory.PERFORMANCE,
                    severity=Severity.LOW,
                    message="Consider using set/dict comprehension instead of converting from list",
                    line=line_num,
                    tool='performance_analyzer',
                    suggestion="Use {x for x in ...} or {k: v for ...} syntax"
                ))
        
        return issues


class ClaudeAnalyzer(StaticAnalyzer):
    """AI-powered code analysis using Claude"""
    
    def __init__(self, api_key: str = None):
        super().__init__()
        self.api_key = api_key or os.environ.get('ANTHROPIC_API_KEY')
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY must be set in environment or passed to constructor")
        self.client = anthropic.Anthropic(api_key=self.api_key)
    
    def analyze(self, code: str, file_path: str = None) -> List[CodeIssue]:
        """Use Claude to analyze code for bugs, security, readability, and performance"""
        issues = []
        
        prompt = f"""You are an expert Python code reviewer. Analyze the following Python code for:
1. Bugs and logic errors
2. Security vulnerabilities
3. Readability and maintainability issues
4. Performance problems

For each issue found, provide:
- Category (bug/security/readability/performance)
- Severity (critical/high/medium/low/info)
- Line number (if applicable)
- Description of the issue
- Suggested fix

Format your response as a JSON array of issues. Each issue should have this structure:
{{
  "category": "bug|security|readability|performance",
  "severity": "critical|high|medium|low|info",
  "line": <line_number or null>,
  "message": "description of the issue",
  "suggestion": "how to fix it"
}}

Only return the JSON array, nothing else.

Code to review:
```python
{code}
```"""

        try:
            message = self.client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=4000,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )
            
            # Extract text from response
            response_text = message.content[0].text
            
            # Try to extract JSON from the response
            # Claude might wrap it in markdown code blocks
            json_match = re.search(r'```(?:json)?\s*(\[.*?\])\s*```', response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                # Try to find JSON array directly
                json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
                if json_match:
                    json_str = json_match.group(0)
                else:
                    json_str = response_text
            
            # Parse the JSON
            claude_issues = json.loads(json_str)
            
            # Convert to CodeIssue objects
            for issue in claude_issues:
                try:
                    category = IssueCategory(issue.get('category', 'bug'))
                    severity = Severity(issue.get('severity', 'medium'))
                    
                    issues.append(CodeIssue(
                        category=category,
                        severity=severity,
                        message=issue.get('message', ''),
                        line=issue.get('line'),
                        tool='claude',
                        suggestion=issue.get('suggestion', '')
                    ))
                except (ValueError, KeyError) as e:
                    print(f"Warning: Skipping malformed issue from Claude: {e}")
                    continue
        
        except anthropic.APIError as e:
            print(f"Error calling Claude API: {e}")
        except json.JSONDecodeError as e:
            print(f"Error parsing Claude response as JSON: {e}")
            print(f"Response was: {response_text[:200]}...")
        except Exception as e:
            print(f"Unexpected error in Claude analysis: {e}")
        
        return issues


class CodeReviewer:
    """Main code reviewer orchestrator"""
    
    def __init__(self, use_ai: bool = False, api_key: str = None):
        """
        Initialize code reviewer
        
        Args:
            use_ai: Whether to include AI-powered analysis (requires API key)
            api_key: Anthropic API key (or set ANTHROPIC_API_KEY env var)
        """
        self.analyzers: List[StaticAnalyzer] = [
            PylintAnalyzer(),
            BanditAnalyzer(),
            PerformanceAnalyzer(),
        ]
        
        if use_ai:
            try:
                self.analyzers.append(ClaudeAnalyzer(api_key))
                print("AI-powered analysis enabled with Claude")
            except ValueError as e:
                print(f"Warning: {e}")
                print("Continuing with static analysis only")
    
    def review(self, code: str, file_path: str = None) -> Dict[str, Any]:
        """
        Perform comprehensive code review
        
        Args:
            code: Python code string to analyze
            file_path: Optional file path (for better error messages)
        
        Returns:
            Dictionary containing all issues grouped by category
        """
        all_issues = []
        
        # Run all static analyzers
        for analyzer in self.analyzers:
            try:
                issues = analyzer.analyze(code, file_path)
                all_issues.extend(issues)
            except Exception as e:
                print(f"Error running {analyzer.name}: {e}")
        
        # Group issues by category
        results = {
            'total_issues': len(all_issues),
            'issues_by_category': self._group_by_category(all_issues),
            'issues_by_severity': self._group_by_severity(all_issues),
            'all_issues': [issue.to_dict() for issue in all_issues]
        }
        
        return results
    
    def _group_by_category(self, issues: List[CodeIssue]) -> Dict[str, int]:
        """Count issues by category"""
        counts = {cat.value: 0 for cat in IssueCategory}
        for issue in issues:
            counts[issue.category.value] += 1
        return counts
    
    def _group_by_severity(self, issues: List[CodeIssue]) -> Dict[str, int]:
        """Count issues by severity"""
        counts = {sev.value: 0 for sev in Severity}
        for issue in issues:
            counts[issue.severity.value] += 1
        return counts
    
    def print_report(self, results: Dict[str, Any]):
        """Print a formatted report of the review results"""
        print("\n" + "="*60)
        print("CODE REVIEW REPORT")
        print("="*60)
        
        print(f"\nTotal Issues Found: {results['total_issues']}")
        
        print("\nIssues by Category:")
        for category, count in results['issues_by_category'].items():
            if count > 0:
                print(f"  {category.capitalize()}: {count}")
        
        print("\nIssues by Severity:")
        for severity, count in results['issues_by_severity'].items():
            if count > 0:
                print(f"  {severity.capitalize()}: {count}")
        
        print("\nDetailed Issues:")
        print("-" * 60)
        
        for issue_dict in results['all_issues']:
            issue = CodeIssue(**{k: (IssueCategory(v) if k == 'category' else 
                                    Severity(v) if k == 'severity' else v) 
                                for k, v in issue_dict.items()})
            
            print(f"\n[{issue.severity.value.upper()}] {issue.category.value.upper()}")
            if issue.line:
                print(f"Line {issue.line}: {issue.message}")
            else:
                print(f"{issue.message}")
            
            if issue.suggestion:
                print(f"Suggestion: {issue.suggestion}")
            print(f"Tool: {issue.tool}")


# Example usage
if __name__ == "__main__":
    # Sample code to review
    sample_code = """
import pickle
import os

def process_data(items):
    result = ""
    for item in items:
        result += str(item) + ", "
    return result

def load_user_data(filename):
    # Security issue: using pickle
    with open(filename, 'rb') as f:
        data = pickle.load(f)
    return data

def find_matches(list1, list2):
    # Performance issue: nested loops
    matches = []
    for item1 in list1:
        for item2 in list2:
            if item1 == item2:
                matches.append(item1)
    return matches

def divide_numbers(a, b):
    # Bug: no zero check
    return a / b

# Style issue: unused import
# Performance: inefficient set creation
unique_items = set([1, 2, 3, 4, 5])
"""
    
    # Run with static analysis only
    print("\n" + "="*60)
    print("RUNNING STATIC ANALYSIS ONLY")
    print("="*60)
    reviewer = CodeReviewer(use_ai=False)
    results = reviewer.review(sample_code)
    reviewer.print_report(results)
    
    # Run with AI analysis (requires ANTHROPIC_API_KEY environment variable)
    print("\n\n" + "="*60)
    print("RUNNING WITH AI-POWERED ANALYSIS")
    print("="*60)
    print("Set ANTHROPIC_API_KEY environment variable to enable AI analysis")
    
    try:
        ai_reviewer = CodeReviewer(use_ai=True, api_key=None)
        ai_results = ai_reviewer.review(sample_code)
        ai_reviewer.print_report(ai_results)
    except Exception as e:
        print(f"Could not run AI analysis: {e}")
        print("Continuing with static analysis results only")