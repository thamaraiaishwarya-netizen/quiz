"""Thread-safe, process-safe, atomic JSON storage with automatic backups."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable

from werkzeug.security import generate_password_hash

if os.name == "nt":
    import msvcrt
else:
    import fcntl


DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
MAX_BACKUPS_PER_FILE = 20
QUIZ_DURATION_SECONDS = 600  # 10 minutes
PASS_PERCENTAGE = 50.0


def _build_default_questions() -> dict[str, list[dict[str, Any]]]:
    """Return initial question bank organized by domain (10 questions per domain)."""
    return {
        "Python": [
            {
                "id": "PY01",
                "question": "Which keyword is used to define a function in Python?",
                "options": ["func", "define", "def", "function"],
                "correct_answer": "def",
                "marks": 1,
            },
            {
                "id": "PY02",
                "question": "What is the output of len([10, 20, 30, 40])?",
                "options": ["3", "4", "5", "Error"],
                "correct_answer": "4",
                "marks": 1,
            },
            {
                "id": "PY03",
                "question": "Which Python data type is immutable?",
                "options": ["list", "dict", "set", "tuple"],
                "correct_answer": "tuple",
                "marks": 1,
            },
            {
                "id": "PY04",
                "question": "What does the 'break' statement do inside a loop?",
                "options": [
                    "Skips the current iteration",
                    "Terminates the loop immediately",
                    "Restarts the loop from index 0",
                    "Pauses execution for 1 second",
                ],
                "correct_answer": "Terminates the loop immediately",
                "marks": 1,
            },
            {
                "id": "PY05",
                "question": "Which built-in function returns the data type of an object?",
                "options": ["typeof()", "dtype()", "type()", "kind()"],
                "correct_answer": "type()",
                "marks": 1,
            },
            {
                "id": "PY06",
                "question": "How do you start a single-line comment in Python?",
                "options": ["//", "/*", "#", "--"],
                "correct_answer": "#",
                "marks": 1,
            },
            {
                "id": "PY07",
                "question": "What is the result of 2 ** 3 in Python?",
                "options": ["6", "8", "9", "5"],
                "correct_answer": "8",
                "marks": 1,
            },
            {
                "id": "PY08",
                "question": "Which method adds a single element to the end of a list?",
                "options": ["add()", "push()", "append()", "insert_end()"],
                "correct_answer": "append()",
                "marks": 1,
            },
            {
                "id": "PY09",
                "question": "Which block handles exceptions raised in a try block?",
                "options": ["catch", "except", "error", "handle"],
                "correct_answer": "except",
                "marks": 1,
            },
            {
                "id": "PY10",
                "question": "Which module in Python's standard library is used for JSON parsing?",
                "options": ["json", "pickle", "csv", "marshal"],
                "correct_answer": "json",
                "marks": 1,
            },
        ],
        "Web Development": [
            {
                "id": "WEB01",
                "question": "What does HTML stand for?",
                "options": [
                    "Hyper Text Markup Language",
                    "High Transfer Machine Language",
                    "Hyperlink Text Management Language",
                    "Home Tool Markup Language",
                ],
                "correct_answer": "Hyper Text Markup Language",
                "marks": 1,
            },
            {
                "id": "WEB02",
                "question": "Which CSS property controls the text color of an element?",
                "options": ["font-color", "text-style", "color", "foreground"],
                "correct_answer": "color",
                "marks": 1,
            },
            {
                "id": "WEB03",
                "question": "Which HTTP method is typically used to submit form data to create a resource?",
                "options": ["GET", "POST", "HEAD", "OPTIONS"],
                "correct_answer": "POST",
                "marks": 1,
            },
            {
                "id": "WEB04",
                "question": "Which HTML tag is used to include an external JavaScript file?",
                "options": ["<js>", "<javascript>", "<script>", "<link>"],
                "correct_answer": "<script>",
                "marks": 1,
            },
            {
                "id": "WEB05",
                "question": "In Bootstrap 5, which class creates a responsive fixed-width container?",
                "options": [".wrapper", ".container", ".box-fluid", ".grid-wrap"],
                "correct_answer": ".container",
                "marks": 1,
            },
            {
                "id": "WEB06",
                "question": "Which HTTP status code indicates that a resource was not found?",
                "options": ["200", "301", "404", "500"],
                "correct_answer": "404",
                "marks": 1,
            },
            {
                "id": "WEB07",
                "question": "Which CSS layout model is best suited for two-dimensional rows and columns?",
                "options": ["CSS Grid", "Inline Block", "Float", "Table-Cell"],
                "correct_answer": "CSS Grid",
                "marks": 1,
            },
            {
                "id": "WEB08",
                "question": "Which JavaScript method selects the first element matching a CSS selector?",
                "options": [
                    "document.getElement()",
                    "document.querySelector()",
                    "document.selectOne()",
                    "document.find()",
                ],
                "correct_answer": "document.querySelector()",
                "marks": 1,
            },
            {
                "id": "WEB09",
                "question": "What does DOM stand for in web development?",
                "options": [
                    "Document Object Model",
                    "Data Output Mechanism",
                    "Dynamic Object Mapping",
                    "Document Order Management",
                ],
                "correct_answer": "Document Object Model",
                "marks": 1,
            },
            {
                "id": "WEB10",
                "question": "Which HTML attribute provides alternative text for an image?",
                "options": ["title", "src", "alt", "caption"],
                "correct_answer": "alt",
                "marks": 1,
            },
        ],
        "Data Structures": [
            {
                "id": "DS01",
                "question": "Which data structure follows the LIFO (Last In, First Out) principle?",
                "options": ["Queue", "Stack", "Linked List", "Hash Table"],
                "correct_answer": "Stack",
                "marks": 1,
            },
            {
                "id": "DS02",
                "question": "What is the time complexity of binary search on a sorted array of size n?",
                "options": ["O(n)", "O(n log n)", "O(log n)", "O(1)"],
                "correct_answer": "O(log n)",
                "marks": 1,
            },
            {
                "id": "DS03",
                "question": "Which data structure follows the FIFO (First In, First Out) principle?",
                "options": ["Stack", "Queue", "Binary Tree", "Graph"],
                "correct_answer": "Queue",
                "marks": 1,
            },
            {
                "id": "DS04",
                "question": "In a singly linked list, each node contains data and a pointer to what?",
                "options": [
                    "The previous node",
                    "The root node",
                    "The next node",
                    "Both adjacent nodes",
                ],
                "correct_answer": "The next node",
                "marks": 1,
            },
            {
                "id": "DS05",
                "question": "Which tree traversal visits the left subtree, root, and then right subtree?",
                "options": ["Preorder", "Inorder", "Postorder", "Level-order"],
                "correct_answer": "Inorder",
                "marks": 1,
            },
            {
                "id": "DS06",
                "question": "What is the average-case time complexity for lookup in a hash table?",
                "options": ["O(1)", "O(log n)", "O(n)", "O(n^2)"],
                "correct_answer": "O(1)",
                "marks": 1,
            },
            {
                "id": "DS07",
                "question": "Which data structure is typically used to implement Breadth-First Search (BFS)?",
                "options": ["Stack", "Queue", "Priority Queue", "Trie"],
                "correct_answer": "Queue",
                "marks": 1,
            },
            {
                "id": "DS08",
                "question": "What is the maximum number of children a node can have in a binary tree?",
                "options": ["1", "2", "3", "Unlimited"],
                "correct_answer": "2",
                "marks": 1,
            },
            {
                "id": "DS09",
                "question": "Which sorting algorithm has the best average-case time complexity of O(n log n)?",
                "options": ["Bubble Sort", "Insertion Sort", "Merge Sort", "Selection Sort"],
                "correct_answer": "Merge Sort",
                "marks": 1,
            },
            {
                "id": "DS10",
                "question": "Which structure stores key-value pairs using a hash function?",
                "options": ["Hash Map", "Binary Heap", "Deque", "Adjacency Matrix"],
                "correct_answer": "Hash Map",
                "marks": 1,
            },
        ],
        "Computer Networks": [
            {
                "id": "CN01",
                "question": "How many layers are in the OSI reference model?",
                "options": ["4", "5", "7", "8"],
                "correct_answer": "7",
                "marks": 1,
            },
            {
                "id": "CN02",
                "question": "Which protocol translates domain names into IP addresses?",
                "options": ["DHCP", "DNS", "ARP", "FTP"],
                "correct_answer": "DNS",
                "marks": 1,
            },
            {
                "id": "CN03",
                "question": "What is the default port number for HTTPS?",
                "options": ["21", "80", "443", "8080"],
                "correct_answer": "443",
                "marks": 1,
            },
            {
                "id": "CN04",
                "question": "Which transport protocol is connection-oriented and reliable?",
                "options": ["UDP", "TCP", "ICMP", "IP"],
                "correct_answer": "TCP",
                "marks": 1,
            },
            {
                "id": "CN05",
                "question": "Which network device operates primarily at the Data Link layer (Layer 2)?",
                "options": ["Hub", "Switch", "Router", "Repeater"],
                "correct_answer": "Switch",
                "marks": 1,
            },
            {
                "id": "CN06",
                "question": "What is the bit length of an IPv4 address?",
                "options": ["16 bits", "32 bits", "64 bits", "128 bits"],
                "correct_answer": "32 bits",
                "marks": 1,
            },
            {
                "id": "CN07",
                "question": "Which protocol is used to automatically assign IP addresses on a network?",
                "options": ["SMTP", "DHCP", "SNMP", "SSH"],
                "correct_answer": "DHCP",
                "marks": 1,
            },
            {
                "id": "CN08",
                "question": "Which command tests network reachability to a host using ICMP Echo requests?",
                "options": ["netstat", "ping", "nslookup", "ifconfig"],
                "correct_answer": "ping",
                "marks": 1,
            },
            {
                "id": "CN09",
                "question": "What does MAC stand for in networking?",
                "options": [
                    "Media Access Control",
                    "Multiple Address Channel",
                    "Machine Allocation Code",
                    "Memory Access Controller",
                ],
                "correct_answer": "Media Access Control",
                "marks": 1,
            },
            {
                "id": "CN10",
                "question": "Which OSI layer is responsible for routing packets between networks?",
                "options": ["Physical", "Data Link", "Network", "Presentation"],
                "correct_answer": "Network",
                "marks": 1,
            },
        ],
        "Cyber Security": [
            {
                "id": "CS01",
                "question": "What does the CIA triad in cybersecurity stand for?",
                "options": [
                    "Control, Inspection, Access",
                    "Confidentiality, Integrity, Availability",
                    "Cryptography, Identity, Authorization",
                    "Compliance, Intelligence, Auditing",
                ],
                "correct_answer": "Confidentiality, Integrity, Availability",
                "marks": 1,
            },
            {
                "id": "CS02",
                "question": "Which attack tricks users into revealing credentials via fraudulent emails or websites?",
                "options": ["Phishing", "DDoS", "Port Scanning", "Buffer Overflow"],
                "correct_answer": "Phishing",
                "marks": 1,
            },
            {
                "id": "CS03",
                "question": "Why should passwords be stored as salted cryptographic hashes rather than plain text?",
                "options": [
                    "To compress storage size",
                    "To speed up network routing",
                    "To protect passwords if the storage file is compromised",
                    "To allow staff to read student passwords",
                ],
                "correct_answer": "To protect passwords if the storage file is compromised",
                "marks": 1,
            },
            {
                "id": "CS04",
                "question": "What does HTTPS use to encrypt communication between browser and server?",
                "options": ["TLS/SSL", "FTP", "Telnet", "SNMP"],
                "correct_answer": "TLS/SSL",
                "marks": 1,
            },
            {
                "id": "CS05",
                "question": "Which security principle grants users only the permissions required for their tasks?",
                "options": [
                    "Least Privilege",
                    "Security by Obscurity",
                    "Open Access",
                    "Single Point of Failure",
                ],
                "correct_answer": "Least Privilege",
                "marks": 1,
            },
            {
                "id": "CS06",
                "question": "What is Two-Factor Authentication (2FA)?",
                "options": [
                    "Using two different browsers",
                    "Requiring two independent forms of verification",
                    "Changing passwords twice a day",
                    "Encrypting files twice with the same key",
                ],
                "correct_answer": "Requiring two independent forms of verification",
                "marks": 1,
            },
            {
                "id": "CS07",
                "question": "Which vulnerability occurs when untrusted input is executed as script in a user's browser?",
                "options": [
                    "Cross-Site Scripting (XSS)",
                    "ARP Spoofing",
                    "SYN Flood",
                    "DNS Poisoning",
                ],
                "correct_answer": "Cross-Site Scripting (XSS)",
                "marks": 1,
            },
            {
                "id": "CS08",
                "question": "What is the main purpose of a firewall?",
                "options": [
                    "Increase CPU clock speed",
                    "Monitor and filter incoming/outgoing network traffic",
                    "Defragment hard drives",
                    "Compile source code",
                ],
                "correct_answer": "Monitor and filter incoming/outgoing network traffic",
                "marks": 1,
            },
            {
                "id": "CS09",
                "question": "Which type of malware encrypts a victim's files and demands payment for decryption?",
                "options": ["Spyware", "Adware", "Ransomware", "Rootkit"],
                "correct_answer": "Ransomware",
                "marks": 1,
            },
            {
                "id": "CS10",
                "question": "Why must quiz answers be evaluated on the server instead of in browser JavaScript?",
                "options": [
                    "JavaScript cannot compare strings",
                    "Clients can inspect and tamper with browser-side code",
                    "Browsers do not support JSON",
                    "Server evaluation reduces HTML size",
                ],
                "correct_answer": "Clients can inspect and tamper with browser-side code",
                "marks": 1,
            },
        ],
    }


def _build_default_staff() -> list[dict[str, Any]]:
    """Return initial staff directory with hashed passwords."""
    return [
        {
            "staff_id": "STF001",
            "username": "admin",
            "name": "Admin",
            "department": "Administration",
            "password_hash": generate_password_hash("admin123"),
        },
        {
            "staff_id": "STF002",
            "username": "kumar",
            "name": "Kumar",
            "department": "Computer Science",
            "password_hash": generate_password_hash("staff123"),
        },
        {
            "staff_id": "STF003",
            "username": "priya",
            "name": "Priya",
            "department": "Information Technology",
            "password_hash": generate_password_hash("staff123"),
        },
        {
            "staff_id": "STF004",
            "username": "anand",
            "name": "Anand",
            "department": "Cyber Security",
            "password_hash": generate_password_hash("staff123"),
        },
    ]


class JSONStorage:
    """Concurrent-safe JSON file storage with OS-level locking, atomic writes, and backups."""

    def __init__(self, data_dir: str = DEFAULT_DATA_DIR) -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.backup_dir = os.path.join(self.data_dir, "backups")
        self.lock_dir = os.path.join(self.data_dir, ".locks")
        self._thread_locks_guard = threading.Lock()
        self._thread_locks: dict[str, threading.RLock] = {}
        self.ensure_initialized()

    def _get_thread_lock(self, filename: str) -> threading.RLock:
        with self._thread_locks_guard:
            if filename not in self._thread_locks:
                self._thread_locks[filename] = threading.RLock()
            return self._thread_locks[filename]

    def _file_path(self, filename: str) -> str:
        safe_name = os.path.basename(filename)
        return os.path.join(self.data_dir, safe_name)

    @contextmanager
    def locked_file(self, filename: str, timeout: float = 10.0):
        """Acquire both a thread-level RLock and an OS-level advisory file lock."""
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.lock_dir, exist_ok=True)
        thread_lock = self._get_thread_lock(filename)
        lock_file_path = os.path.join(self.lock_dir, f"{os.path.basename(filename)}.lock")

        with thread_lock:
            lock_fd = os.open(lock_file_path, os.O_CREAT | os.O_RDWR)
            acquired = False
            deadline = time.monotonic() + timeout
            try:
                while True:
                    try:
                        if os.name == "nt":
                            os.lseek(lock_fd, 0, os.SEEK_SET)
                            msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)
                        else:
                            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(
                                f"Timed out acquiring lock for {filename}"
                            )
                        time.sleep(0.01)
                yield
            finally:
                if acquired:
                    try:
                        if os.name == "nt":
                            os.lseek(lock_fd, 0, os.SEEK_SET)
                            msvcrt.locking(lock_fd, msvcrt.LK_UNLCK, 1)
                        else:
                            fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(lock_fd)

    def ensure_initialized(self) -> None:
        """Create data directories and seed JSON files if missing."""
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        os.makedirs(self.lock_dir, exist_ok=True)

        defaults: dict[str, Callable[[], Any]] = {
            "students.json": list,
            "results.json": list,
            "questions.json": _build_default_questions,
            "staff.json": _build_default_staff,
        }
        for filename, factory in defaults.items():
            path = self._file_path(filename)
            if not os.path.exists(path):
                with self.locked_file(filename):
                    if not os.path.exists(path):
                        self._write_atomic_unlocked(filename, factory(), create_backup=False)

    def _create_backup_unlocked(self, filename: str) -> None:
        """Copy the existing JSON file into data/backups/ and prune old backups."""
        src = self._file_path(filename)
        if not os.path.exists(src):
            return
        os.makedirs(self.backup_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_name = f"{filename}.{stamp}.bak"
        dst = os.path.join(self.backup_dir, backup_name)
        shutil.copy2(src, dst)

        prefix = f"{filename}."
        existing = sorted(
            f for f in os.listdir(self.backup_dir) if f.startswith(prefix) and f.endswith(".bak")
        )
        while len(existing) > MAX_BACKUPS_PER_FILE:
            oldest = existing.pop(0)
            try:
                os.remove(os.path.join(self.backup_dir, oldest))
            except OSError:
                pass

    def _read_unlocked(self, filename: str, default: Any = None) -> Any:
        path = self._file_path(filename)
        if not os.path.exists(path):
            return default if default is not None else []
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write_atomic_unlocked(
        self, filename: str, data: Any, create_backup: bool = True
    ) -> None:
        path = self._file_path(filename)
        os.makedirs(self.data_dir, exist_ok=True)
        if create_backup and os.path.exists(path):
            self._create_backup_unlocked(filename)

        fd, tmp_path = tempfile.mkstemp(
            prefix=f".{filename}.", suffix=".tmp", dir=self.data_dir
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                json.dump(data, tmp_file, indent=2, ensure_ascii=False)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    def read_json(self, filename: str, default: Any = None) -> Any:
        """Read JSON data safely under lock."""
        with self.locked_file(filename):
            return self._read_unlocked(filename, default=default)

    def write_json(self, filename: str, data: Any, create_backup: bool = True) -> None:
        """Write JSON data atomically with backup under lock."""
        with self.locked_file(filename):
            self._write_atomic_unlocked(filename, data, create_backup=create_backup)

    def update_json(
        self,
        filename: str,
        modifier: Callable[[Any], Any],
        default: Any = None,
    ) -> Any:
        """Atomically read, modify, and write JSON under a single lock."""
        with self.locked_file(filename):
            current = self._read_unlocked(filename, default=default)
            updated = modifier(current)
            self._write_atomic_unlocked(filename, updated, create_backup=True)
            return updated

    def generate_attempt_id(self) -> str:
        """Generate a unique sequential attempt ID like QUIZ20260001."""
        year = datetime.now().strftime("%Y")
        prefix = f"QUIZ{year}"
        with self.locked_file("students.json"):
            students = self._read_unlocked("students.json", default=[])
            max_seq = 0
            for record in students:
                aid = str(record.get("attempt_id", ""))
                if aid.startswith(prefix):
                    suffix = aid[len(prefix) :]
                    if suffix.isdigit():
                        max_seq = max(max_seq, int(suffix))
            return f"{prefix}{max_seq + 1:04d}"

    def register_student_attempt(
        self,
        student_name: str,
        student_id: str,
        staff_name: str,
        domain: str,
        scheduled_datetime: str,
        question_ids: list[str],
        form_token: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Atomically register a student attempt and prevent accidental duplicates.

        Returns (attempt_record, created_new).
        """
        year = datetime.now().strftime("%Y")
        prefix = f"QUIZ{year}"
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        normalized_sid = student_id.strip().upper()

        with self.locked_file("students.json"):
            students = self._read_unlocked("students.json", default=[])

            # Prevent accidental double submission of the same registration form token
            if form_token:
                for existing in students:
                    if existing.get("form_token") == form_token:
                        return existing, False

            max_seq = 0
            for record in students:
                aid = str(record.get("attempt_id", ""))
                if aid.startswith(prefix):
                    suffix = aid[len(prefix) :]
                    if suffix.isdigit():
                        max_seq = max(max_seq, int(suffix))

            attempt_id = f"{prefix}{max_seq + 1:04d}"
            attempt_record = {
                "attempt_id": attempt_id,
                "student_id": normalized_sid,
                "student_name": student_name.strip(),
                "staff_name": staff_name.strip(),
                "domain": domain.strip(),
                "scheduled_datetime": scheduled_datetime.strip(),
                "registered_at": now_iso,
                "started_at_ts": time.time(),
                "duration_seconds": QUIZ_DURATION_SECONDS,
                "question_ids": question_ids,
                "status": "in_progress",
                "form_token": form_token,
            }
            students.append(attempt_record)
            self._write_atomic_unlocked("students.json", students, create_backup=True)
            return attempt_record, True

    def save_quiz_result_once(
        self,
        attempt_id: str,
        answers: dict[str, str],
        auto_submitted: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """Evaluate answers on the server and save the result at most once per attempt.

        Returns (result_record, newly_created).
        """
        questions_by_domain = self.read_json("questions.json", default={})

        # Lock results.json first, then students.json (consistent lock order prevents deadlocks)
        with self.locked_file("results.json"):
            results = self._read_unlocked("results.json", default=[])
            for existing in results:
                if existing.get("attempt_id") == attempt_id:
                    return existing, False

            with self.locked_file("students.json"):
                students = self._read_unlocked("students.json", default=[])
                attempt = next(
                    (s for s in students if s.get("attempt_id") == attempt_id), None
                )
                if attempt is None:
                    raise KeyError(f"Attempt ID '{attempt_id}' not found")

                domain = attempt["domain"]
                domain_questions = questions_by_domain.get(domain, [])
                question_lookup = {q["id"]: q for q in domain_questions}

                q_ids = attempt.get("question_ids") or [q["id"] for q in domain_questions]
                total_questions = len(q_ids)
                correct_answers = 0
                wrong_answers = 0
                total_marks = 0
                obtained_marks = 0
                breakdown = []

                for qid in q_ids:
                    q = question_lookup.get(qid)
                    if not q:
                        continue
                    marks = int(q.get("marks", 1))
                    total_marks += marks
                    submitted_ans = str(answers.get(qid, "")).strip()
                    correct_ans = str(q["correct_answer"]).strip()
                    is_correct = submitted_ans == correct_ans and submitted_ans != ""
                    if is_correct:
                        correct_answers += 1
                        obtained_marks += marks
                    else:
                        wrong_answers += 1

                    breakdown.append(
                        {
                            "id": qid,
                            "question": q["question"],
                            "selected_answer": submitted_ans or "Not Answered",
                            "correct_answer": correct_ans,
                            "is_correct": is_correct,
                            "marks": marks,
                            "awarded_marks": marks if is_correct else 0,
                        }
                    )

                percentage = (
                    round((obtained_marks / total_marks) * 100, 2)
                    if total_marks > 0
                    else 0.0
                )
                if percentage.is_integer():
                    percentage_val: int | float = int(percentage)
                else:
                    percentage_val = percentage

                now = datetime.now()
                started_ts = float(attempt.get("started_at_ts", time.time()))
                time_taken = max(0, int(round(time.time() - started_ts)))
                duration = int(attempt.get("duration_seconds", QUIZ_DURATION_SECONDS))
                time_taken = min(time_taken, duration)

                result_record = {
                    "attempt_id": attempt_id,
                    "student_id": attempt["student_id"],
                    "student_name": attempt["student_name"],
                    "staff_name": attempt["staff_name"],
                    "domain": domain,
                    "total_questions": total_questions,
                    "correct_answers": correct_answers,
                    "wrong_answers": wrong_answers,
                    "total_marks": total_marks,
                    "obtained_marks": obtained_marks,
                    "percentage": percentage_val,
                    "status": "Pass" if percentage >= PASS_PERCENTAGE else "Fail",
                    "date": now.strftime("%Y-%m-%d"),
                    "quiz_datetime": attempt.get("scheduled_datetime")
                    or attempt.get("registered_at")
                    or now.strftime("%Y-%m-%d %H:%M"),
                    "submitted_at": now.strftime("%Y-%m-%d %H:%M:%S"),
                    "time_taken_seconds": time_taken,
                    "auto_submitted": bool(auto_submitted),
                    "breakdown": breakdown,
                }

                results.append(result_record)
                self._write_atomic_unlocked("results.json", results, create_backup=True)

                attempt["status"] = "completed"
                attempt["submitted_at"] = result_record["submitted_at"]
                self._write_atomic_unlocked("students.json", students, create_backup=True)

                return result_record, True


# Default shared storage instance used by the Flask app
storage = JSONStorage()
