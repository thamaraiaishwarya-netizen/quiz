# Smart Quiz Management System

A full-stack Python Flask online quiz portal with **server-side atomic JSON storage** (no database required), supporting multiple concurrent students across different computers on a local network.

## Features

- **Student Registration (`/register`)**: Validates Student Name, Student ID, Staff Name, Domain, and Date/Time; generates a unique sequential Attempt ID (e.g. `QUIZ20260001`); prevents accidental duplicate form submissions.
- **Interactive Quiz Portal (`/quiz/<attempt_id>`)**: Domain-based multiple-choice questions (4 options, 1 correct answer), countdown timer, question navigation palette with status indicators (Current, Answered, Visited, Not Visited), Next/Previous buttons, confirmation modal, and automatic submission when the timer expires.
- **Server-Side Scoring & Result Page (`/result/<attempt_id>`)**: Correct answers are never sent to the browser before submission. Marks, percentage, and Pass/Fail status are calculated exclusively on the Flask server. Supports **Download as PDF** and **Print Result**.
- **Protected Staff Dashboard (`/staff/login`, `/staff/dashboard`, `/staff/records`)**:
  - Hashed password authentication (`werkzeug.security`)
  - Total submissions, unique students, average marks, pass rate, and domain overview
  - Search by Student Name / Student ID / Attempt ID
  - Filter by Staff Name, Domain, and Date
  - View individual student scorecards and export filtered/all records to **CSV**
- **Concurrent-Safe JSON Storage (`storage.py`)**:
  - Thread-level `RLock` + OS-level file locking (`msvcrt` on Windows, `fcntl` on Linux/macOS)
  - Atomic writes via temporary files + `os.replace()`
  - Automatic backups in `data/backups/`
  - Auto-creates `data/students.json`, `data/questions.json`, `data/results.json`, and `data/staff.json` on startup if missing

## Default Staff Credentials

| Username | Name  | Department             | Password   |
| -------- | ----- | ---------------------- | ---------- |
| `admin`  | Admin | Administration         | `admin123` |
| `kumar`  | Kumar | Computer Science       | `staff123` |
| `priya`  | Priya | Information Technology | `staff123` |
| `anand`  | Anand | Cyber Security         | `staff123` |

## Windows Installation & Run Instructions

1. **Open PowerShell** in the project folder (`c:\Users\CS VAD\Desktop\quiz`).
2. **Create and activate a virtual environment**:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
3. **Install required Python packages**:
   ```powershell
   pip install -r requirements.txt
   ```
4. **Run the Flask application**:
   ```powershell
   python app.py
   ```
5. **Access the portal**:
   - On the server computer: `http://127.0.0.1:5000`
   - From other computers on the same network: `http://<SERVER-LOCAL-IP>:5000` (find your IP with `ipconfig`).

## Running Tests

```powershell
.\venv\Scripts\pytest.exe -v
```
