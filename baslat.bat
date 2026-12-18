@echo off
rem BudgetRoute: API ve arayuzu birlikte baslatir. Cift tiklamak yeterli.
cd /d "%~dp0"
start "BudgetRoute API" /min cmd /k python -m backend.api
cd frontend
if not exist node_modules call npm install
start "" /min cmd /c "timeout /t 8 >nul & start http://localhost:3000"
call npm run dev
pause
