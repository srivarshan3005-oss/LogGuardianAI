@echo off
REM LogGuardian AI - one-command dev startup (backend + frontend, no Docker required).
REM Requires: Python 3.11+, Node 18+, and a reachable PostgreSQL server.

echo == LogGuardian AI - setup ==
python scripts\generate_env.py
if errorlevel 1 goto :error

echo.
echo == LogGuardian AI - checking PostgreSQL ==
python scripts\wait_for_postgres.py 10
if errorlevel 1 goto :error

echo.
echo == LogGuardian AI - starting backend ==
cd backend
python -m venv venv
call venv\Scripts\activate.bat
pip install -r requirements.txt
start "LogGuardian Backend" cmd /k "call venv\Scripts\activate.bat && uvicorn app.main:app --reload --port 8000"
cd ..

echo == LogGuardian AI - starting frontend ==
cd frontend
call npm install
call npm run dev

goto :eof

:error
echo.
echo Setup failed - see the message above for how to fix it.
pause
exit /b 1
